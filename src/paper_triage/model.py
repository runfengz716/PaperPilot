import os
import subprocess
from pathlib import Path

from dotenv import load_dotenv
from mini_harness.llm import ModelReply, ToolCall
from openai import OpenAI

from .fixtures import CLEAN
from .storage import ROOT


def key_from_environment():
    load_dotenv(ROOT / ".env", override=False)
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if key:
        return key
    name = os.environ.get("DEEPSEEK_KEY_FILE", "")
    if name and os.name == "nt":
        encrypted = Path(name).read_text(encoding="utf-8")
        command = (
            '$ErrorActionPreference="Stop"; '
            'Import-Module "$PSHOME/Modules/Microsoft.PowerShell.Security/Microsoft.PowerShell.Security.psd1" -ErrorAction Stop; '
            "$s=[Console]::In.ReadToEnd().Trim() | ConvertTo-SecureString; "
            "$p=[Runtime.InteropServices.Marshal]::SecureStringToBSTR($s); "
            "try {[Console]::Out.Write([Runtime.InteropServices.Marshal]::PtrToStringBSTR($p))} "
            "finally {[Runtime.InteropServices.Marshal]::ZeroFreeBSTR($p)}"
        )
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
            input=encrypted,
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    raise ValueError("未配置 DeepSeek 密钥。请填写 .env 的 DEEPSEEK_API_KEY 或 DEEPSEEK_KEY_FILE。")


class DeepSeekModel:
    def __init__(self):
        key = key_from_environment()
        self.name = os.environ.get("DEEPSEEK_MODEL", "deepseek-flash")
        self.client = OpenAI(api_key=key, base_url="https://api.deepseek.com", timeout=45, max_retries=2)

    def complete(self, messages, tools):
        # Upstream normalizes tool calls; this adapter also explicitly disables thinking.
        # No reasoning_content is requested, saved, displayed or put in telemetry.
        try:
            response = self.client.chat.completions.create(
                model=self.name,
                messages=messages,
                tools=tools,
                max_tokens=6000,
                extra_body={"thinking": {"type": "disabled"}},
            )
        except Exception as exc:
            status = getattr(exc, "status_code", None)
            hint = {
                402: "账户余额不足，请充值后恢复任务。",
                401: "密钥认证失败，请在本地检查配置。",
                429: "达到请求限制，请稍后恢复任务。",
            }.get(status, "请检查网络或服务状态后恢复任务。")
            raise RuntimeError(f"DeepSeek 请求失败 ({type(exc).__name__}, status={status})：{hint}") from None
        message = response.choices[0].message
        if response.choices[0].finish_reason == "length":
            raise RuntimeError("模型输出达到上限，未执行截断的工具调用；请恢复任务或缩小修改范围。")
        usage = response.usage
        return ModelReply(
            message.content,
            [ToolCall(t.id, t.function.name, t.function.arguments) for t in message.tool_calls or []],
            {
                "prompt_tokens": usage.prompt_tokens,
                "completion_tokens": usage.completion_tokens,
                "total_tokens": usage.total_tokens,
            }
            if usage
            else {},
        )


class ScriptedDemo:
    """Explicit offline oracle for harness testing; not evidence of model performance."""

    name = "offline-scripted-oracle"

    def __init__(self):
        self.index = 0

    def complete(self, messages, tools):
        import json

        sequence = [
            ("read_file", {"path": "CONTRACT.md"}),
            ("read_file", {"path": "collector.py"}),
            ("run_tests", {}),
            (
                "propose_repair",
                {
                    "path": "collector.py",
                    "content": CLEAN,
                    "diagnosis": "离线固定脚本演示：按预置正确实现修复，不能作为 AI 自主诊断成绩。",
                },
            ),
        ]
        name, args = sequence[min(self.index, len(sequence) - 1)]
        self.index += 1
        return ModelReply(
            "离线控制流程演示",
            [ToolCall(f"offline-{self.index}", name, json.dumps(args, ensure_ascii=False))],
        )
