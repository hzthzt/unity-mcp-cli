from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from .adapters import ADAPTER_BY_ID
from .commands import (
    describe_command,
    invocation_plan,
    invoke_command,
    list_commands,
    search_commands,
)
from .config import AppConfig, load_config
from .discovery import discover_instances, select_instance, wait_for_ready
from .errors import BatchError, CliError, ConfigError, McpError
from .output import write_result
from .persistent import (
    PersistentSessionClient,
    list_persistent_sessions,
    run_daemon,
    start_persistent_session,
    stop_persistent_session,
)
from .session import McpSession

GLOBAL_VALUE_OPTIONS = {
    "--profile",
    "--project",
    "--instance",
    "--format",
    "--timeout",
    "--session",
}
GLOBAL_FLAGS = {"--verify", "--dry-run"}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="unity-mcp-cli")
    parser.add_argument("--profile")
    parser.add_argument("--project")
    parser.add_argument("--instance")
    parser.add_argument("--format", choices=("text", "json"), default="text", dest="output_format")
    parser.add_argument("--timeout", type=float)
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--session", dest="session_name")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("instances")
    subparsers.add_parser("status")

    commands = subparsers.add_parser("commands").add_subparsers(
        dest="commands_action", required=True
    )
    commands.add_parser("list")
    search = commands.add_parser("search")
    search.add_argument("keyword")
    describe = commands.add_parser("describe")
    describe.add_argument("id")

    invoke = subparsers.add_parser("invoke")
    invoke.add_argument("id")
    _add_json_arguments(invoke)

    scene = subparsers.add_parser("scene").add_subparsers(dest="scene_action", required=True)
    scene.add_parser("hierarchy")
    scene_load = scene.add_parser("load")
    scene_load.add_argument("--path", required=True)
    scene.add_parser("save")

    gameobject = subparsers.add_parser("gameobject").add_subparsers(
        dest="gameobject_action", required=True
    )
    gameobject_find = gameobject.add_parser("find")
    gameobject_find.add_argument("--name", required=True)
    gameobject_create = gameobject.add_parser("create")
    gameobject_create.add_argument("--name", required=True)
    gameobject_delete = gameobject.add_parser("delete")
    gameobject_delete.add_argument("--id", required=True)

    asset = subparsers.add_parser("asset").add_subparsers(dest="asset_action", required=True)
    asset_search = asset.add_parser("search")
    asset_search.add_argument("--query", required=True)
    asset_import = asset.add_parser("import")
    asset_import.add_argument("--path", required=True)

    editor = subparsers.add_parser("editor").add_subparsers(dest="editor_action", required=True)
    editor.add_parser("play")
    editor.add_parser("pause")
    editor.add_parser("stop")

    tests = subparsers.add_parser("tests").add_subparsers(dest="tests_action", required=True)
    tests_run = tests.add_parser("run")
    tests_run.add_argument("--mode", choices=("edit", "play"), default="edit")

    build = subparsers.add_parser("build").add_subparsers(dest="build_action", required=True)
    build_run = build.add_parser("run")
    build_run.add_argument("--target", required=True)

    resources = subparsers.add_parser("resources").add_subparsers(
        dest="resources_action", required=True
    )
    resources.add_parser("list")
    resources.add_parser("templates")
    resource_read = resources.add_parser("read")
    resource_read.add_argument("uri")

    prompts = subparsers.add_parser("prompts").add_subparsers(dest="prompts_action", required=True)
    prompts.add_parser("list")
    prompt_get = prompts.add_parser("get")
    prompt_get.add_argument("name")
    prompt_get.add_argument("--args-json")

    batch = subparsers.add_parser("batch")
    batch.add_argument("file", type=Path)

    sessions = subparsers.add_parser("session").add_subparsers(dest="session_action", required=True)
    session_start = sessions.add_parser("start")
    session_start.add_argument("name")
    sessions.add_parser("list")
    session_stop = sessions.add_parser("stop")
    session_stop.add_argument("name")

    return parser


def main(argv: list[str] | None = None) -> None:
    raw_arguments = list(sys.argv[1:] if argv is None else argv)
    if raw_arguments and raw_arguments[0] == "__session-daemon":
        if len(raw_arguments) != 2:
            raise SystemExit("Internal session daemon requires one bootstrap path")
        asyncio.run(run_daemon(Path(raw_arguments[1])))
        return
    arguments = _normalize_global_options(raw_arguments)
    parser = build_parser()
    namespace = parser.parse_args(arguments)
    output_format = namespace.output_format
    try:
        config = load_config(
            profile=namespace.profile,
            project=namespace.project,
            instance=namespace.instance,
            timeout=namespace.timeout,
        )
        result = asyncio.run(_dispatch(namespace, config))
        write_result(result, output_format)
    except CliError as exc:
        if output_format == "json":
            write_result(exc.as_dict(), "json")
        else:
            write_result(f"Error: {exc.message}", "text", stream=sys.stderr)
        raise SystemExit(int(exc.exit_code)) from None
    except KeyboardInterrupt:
        error = McpError("Operation interrupted")
        if output_format == "json":
            write_result(error.as_dict(), "json")
        else:
            write_result(f"Error: {error.message}", "text", stream=sys.stderr)
        raise SystemExit(int(error.exit_code)) from None
    except Exception as exc:
        error = McpError(f"Unexpected failure: {exc}")
        if output_format == "json":
            write_result(error.as_dict(), "json")
        else:
            write_result(f"Error: {error.message}", "text", stream=sys.stderr)
        raise SystemExit(int(error.exit_code)) from None


async def _dispatch(namespace: argparse.Namespace, config: AppConfig) -> Any:
    if namespace.command == "instances":
        instances = discover_instances(config.registry_dir)
        return {"count": len(instances), "instances": [item.to_dict() for item in instances]}
    if namespace.command == "session":
        return await _dispatch_session(namespace, config)
    if namespace.command == "status":
        return await _status(namespace, config)

    command_id, command_arguments = _stable_command(namespace)
    if namespace.command == "invoke":
        command_id = namespace.id
        command_arguments = _load_json_arguments(namespace)
    if command_id:
        if namespace.dry_run:
            return {"dryRun": True, "plan": invocation_plan(command_id, command_arguments)}
        required = command_id in ADAPTER_BY_ID and ADAPTER_BY_ID[command_id].requires_editor
        async with _open_client(namespace, config, required_editor=required) as client:
            return await invoke_command(
                client, command_id, command_arguments, verify=namespace.verify
            )

    if namespace.command == "commands":
        async with _open_client(namespace, config) as client:
            if namespace.commands_action == "list":
                return await list_commands(client)
            if namespace.commands_action == "search":
                return await search_commands(client, namespace.keyword)
            return await describe_command(client, namespace.id)
    if namespace.command == "resources":
        if namespace.dry_run:
            return {"dryRun": True, "operation": namespace.resources_action}
        async with _open_client(namespace, config) as client:
            if namespace.resources_action == "list":
                return await client.list_resources()
            if namespace.resources_action == "templates":
                return await client.list_resource_templates()
            return await client.read_resource(namespace.uri)
    if namespace.command == "prompts":
        async with _open_client(namespace, config) as client:
            if namespace.prompts_action == "list":
                return await client.list_prompts()
            prompt_arguments = _load_json_text(namespace.args_json, "--args-json")
            if prompt_arguments is not None and not all(
                isinstance(key, str) and isinstance(value, str)
                for key, value in prompt_arguments.items()
            ):
                raise ConfigError("Prompt arguments must contain string values")
            return await client.get_prompt(namespace.name, prompt_arguments)
    if namespace.command == "batch":
        return await _run_batch(namespace, config)
    raise ConfigError(f"Unsupported command '{namespace.command}'")


async def _status(namespace: argparse.Namespace, config: AppConfig) -> dict[str, Any]:
    instance = _ready_instance(config, namespace, timeout=config.timeout)
    if namespace.dry_run:
        return {
            "dryRun": True,
            "instance": instance.to_dict(),
            "resource": "mcpforunity://editor/state",
        }
    async with _open_client(namespace, config, required_editor=True) as client:
        editor_state = await client.read_resource("mcpforunity://editor/state")
        try:
            recent_errors = await client.call_tool(
                "read_console",
                {
                    "action": "get",
                    "types": ["error"],
                    "count": 5,
                    "include_stacktrace": False,
                },
            )
        except CliError as exc:
            recent_errors = {"available": False, "error": exc.as_dict()["error"]}
    return {
        "instance": instance.to_dict(),
        "readiness": {
            "ready": instance.status == "ready",
            "compiling": _find_state(editor_state, "isCompiling", "is_compiling"),
            "domainReload": instance.status == "reloading"
            or bool(
                _find_state(
                    editor_state,
                    "isDomainReloadPending",
                    "is_domain_reload_pending",
                )
            ),
            "playing": _find_state(editor_state, "isPlaying", "is_playing"),
            "paused": _find_state(editor_state, "isPaused", "is_paused"),
            "reason": instance.reason,
        },
        "editor": editor_state,
        "recentErrors": recent_errors,
    }


async def _dispatch_session(namespace: argparse.Namespace, config: AppConfig) -> Any:
    if namespace.session_action == "list":
        sessions = await list_persistent_sessions()
        return {"count": len(sessions), "sessions": sessions}
    if namespace.session_action == "stop":
        return await stop_persistent_session(namespace.name, config.timeout)
    instances = discover_instances(config.registry_dir)
    instance_id: str | None = None
    if instances or config.instance or config.project:
        instance_id = select_instance(
            instances, instance=config.instance, project=config.project
        ).id
    if namespace.dry_run:
        return {"dryRun": True, "name": namespace.name, "instance": instance_id}
    return await start_persistent_session(namespace.name, config, instance_id=instance_id)


async def _run_batch(namespace: argparse.Namespace, config: AppConfig) -> Any:
    value = _load_json_file(namespace.file)
    if isinstance(value, list):
        entries = value
        continue_on_error = False
    elif isinstance(value, dict) and isinstance(value.get("commands"), list):
        entries = value["commands"]
        continue_on_error = bool(value.get("continueOnError", False))
    else:
        raise ConfigError("Batch file must be an array or an object with a 'commands' array")
    parsed = [_parse_batch_entry(item, index) for index, item in enumerate(entries)]
    if namespace.dry_run:
        return {
            "dryRun": True,
            "steps": [invocation_plan(command_id, arguments) for command_id, arguments in parsed],
        }
    requires_editor = any(
        command_id in ADAPTER_BY_ID and ADAPTER_BY_ID[command_id].requires_editor
        for command_id, _ in parsed
    )
    results: list[dict[str, Any]] = []
    failed = False
    async with _open_client(namespace, config, required_editor=requires_editor) as client:
        for index, (command_id, arguments) in enumerate(parsed):
            try:
                result = await invoke_command(
                    client, command_id, arguments, verify=namespace.verify
                )
                results.append(
                    {"index": index, "command": command_id, "success": True, "result": result}
                )
            except CliError as exc:
                failed = True
                results.append({"index": index, "command": command_id, **exc.as_dict()})
                if not continue_on_error:
                    break
    if failed:
        raise BatchError("One or more batch steps failed", details=results)
    return {"success": True, "steps": results}


@asynccontextmanager
async def _open_client(
    namespace: argparse.Namespace,
    config: AppConfig,
    *,
    required_editor: bool = False,
) -> AsyncIterator[Any]:
    if namespace.session_name:
        client = PersistentSessionClient(namespace.session_name, config.timeout)
        if required_editor:
            wait_for_ready(
                config.registry_dir,
                instance=client.metadata.get("instance") or config.instance,
                project=config.project,
                timeout=config.timeout,
            )
        async with client:
            yield client
        return
    instance_id: str | None = None
    if required_editor:
        instance_id = _ready_instance(config, namespace, timeout=config.timeout).id
    elif config.instance or config.project:
        instance_id = select_instance(
            discover_instances(config.registry_dir),
            instance=config.instance,
            project=config.project,
        ).id
    async with McpSession(config, instance_id=instance_id) as client:
        yield client


def _ready_instance(config: AppConfig, namespace: argparse.Namespace, *, timeout: float) -> Any:
    instance = config.instance
    if namespace.session_name:
        client = PersistentSessionClient(namespace.session_name, config.timeout)
        instance = client.metadata.get("instance") or instance
    return wait_for_ready(
        config.registry_dir,
        instance=instance,
        project=config.project,
        timeout=timeout,
    )


def _stable_command(namespace: argparse.Namespace) -> tuple[str | None, dict[str, Any]]:
    if namespace.command == "scene":
        arguments = {"path": namespace.path} if namespace.scene_action == "load" else {}
        return f"scene.{namespace.scene_action}", arguments
    if namespace.command == "gameobject":
        key = "id" if namespace.gameobject_action == "delete" else "name"
        return f"gameobject.{namespace.gameobject_action}", {key: getattr(namespace, key)}
    if namespace.command == "asset":
        key = "query" if namespace.asset_action == "search" else "path"
        return f"asset.{namespace.asset_action}", {key: getattr(namespace, key)}
    if namespace.command == "editor":
        return f"editor.{namespace.editor_action}", {}
    if namespace.command == "tests":
        return "tests.run", {"mode": namespace.mode}
    if namespace.command == "build":
        return "build.run", {"target": namespace.target}
    return None, {}


def _add_json_arguments(parser: argparse.ArgumentParser) -> None:
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--args-json")
    source.add_argument("--args-file", type=Path)
    source.add_argument("--stdin", action="store_true", dest="from_stdin")


def _load_json_arguments(namespace: argparse.Namespace) -> dict[str, Any]:
    if namespace.args_json is not None:
        value = _load_json_text(namespace.args_json, "--args-json")
    elif namespace.args_file is not None:
        value = _load_json_file(namespace.args_file)
    elif namespace.from_stdin:
        value = _load_json_text(sys.stdin.read(), "stdin")
    else:
        value = {}
    if not isinstance(value, dict):
        raise ConfigError("Invocation arguments must be a JSON object")
    return value


def _load_json_file(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"Cannot read JSON file '{path}': {exc}") from exc


def _load_json_text(value: str | None, source: str) -> dict[str, Any] | None:
    if value is None:
        return None
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"Invalid JSON from {source}: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ConfigError(f"JSON from {source} must be an object")
    return parsed


def _parse_batch_entry(value: Any, index: int) -> tuple[str, dict[str, Any]]:
    if not isinstance(value, dict):
        raise ConfigError(f"Batch step {index} must be an object")
    command_id = value.get("command") or value.get("id")
    arguments = value.get("arguments", value.get("args", {}))
    if not isinstance(command_id, str) or not command_id:
        raise ConfigError(f"Batch step {index} is missing a command id")
    if not isinstance(arguments, dict):
        raise ConfigError(f"Batch step {index} arguments must be an object")
    return command_id, arguments


def _find_state(value: Any, *keys: str) -> Any:
    if isinstance(value, dict):
        for key in keys:
            if key in value:
                return value[key]
        for item in value.values():
            found = _find_state(item, *keys)
            if found is not None:
                return found
    if isinstance(value, list):
        for item in value:
            found = _find_state(item, *keys)
            if found is not None:
                return found
    return None


def _normalize_global_options(arguments: list[str]) -> list[str]:
    global_arguments: list[str] = []
    command_arguments: list[str] = []
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        option = argument.split("=", 1)[0]
        if option in GLOBAL_FLAGS:
            global_arguments.append(argument)
        elif option in GLOBAL_VALUE_OPTIONS:
            global_arguments.append(argument)
            if "=" not in argument:
                if index + 1 >= len(arguments):
                    command_arguments.append(argument)
                    index += 1
                    continue
                index += 1
                global_arguments.append(arguments[index])
        else:
            command_arguments.append(argument)
        index += 1
    return [*global_arguments, *command_arguments]


if __name__ == "__main__":
    main()
