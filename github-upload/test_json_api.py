

import os
import json
from pathlib import Path
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv(Path(__file__).resolve().parent / ".env")

api_key = os.getenv("DEEPSEEK_API_KEY")
model = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
base_url = os.getenv(
    "DEEPSEEK_BASE_URL",
    "https://api.deepseek.com"
)

if not api_key:
    raise RuntimeError("未找到 API Key")

client = OpenAI(
    api_key=api_key,
    base_url=base_url,
    timeout=60,
    max_retries=0
)

print("API Key：已配置")
print("API Base URL：", base_url)
print("当前模型：", model)

subtitles = [
    {"id": 1, "text": "皆さん、こんばんは。"},
    {"id": 2, "text": "今日もありがとうございます。"},
    {"id": 3, "text": "それでは、始めましょう。"}
]

try:
    response = client.chat.completions.create(
        model=model,
        messages=[
            {
                "role": "system",
                "content": (
                    "你是一名专业日语字幕翻译员。"
                    "将所有字幕翻译为简体中文。"
                    "必须保留每条字幕的原始id。"
                    "仅返回合法JSON对象，格式为："
                    '{"translations":[{"id":1,"text":"译文"}]}'
                    "不得遗漏任何字幕。"
                )
            },
            {
                "role": "user",
                "content": json.dumps(
                    subtitles,
                    ensure_ascii=False
                )
            }
        ],
        response_format={"type": "json_object"},
        max_tokens=2048,
        stream=False
    )

    choice = response.choices[0]
    content = choice.message.content

    print("\n请求ID：", response.id)
    print("实际模型：", response.model)
    print("结束原因：", choice.finish_reason)
    print("Token统计：", response.usage)
    print("\n原始返回：", repr(content))

    result = json.loads(content or "")
    translations = result["translations"]

    expected_ids = {item["id"] for item in subtitles}
    returned_ids = {item["id"] for item in translations}

    print("\nJSON解析成功")
    print("预期字幕条数：", len(subtitles))
    print("实际返回条数：", len(translations))
    print("缺失字幕编号：", expected_ids - returned_ids)

    print(json.dumps(
        result,
        ensure_ascii=False,
        indent=2
    ))

    if (
        len(translations) == len(subtitles)
        and expected_ids == returned_ids
        and all(
            isinstance(item.get("text"), str)
            and item["text"].strip()
            for item in translations
        )
    ):
        print("\n测试通过：翻译结果完整")
    else:
        print("\n测试失败：翻译结果不完整")

except Exception as e:
    print("\n异常类型：", type(e).__name__)
    print("HTTP状态码：", getattr(e, "status_code", None))
    print("异常信息：", str(e))
