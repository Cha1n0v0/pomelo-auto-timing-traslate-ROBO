
import os
from pathlib import Path
from dotenv import load_dotenv
from openai import OpenAI

# 加载 API 配置
load_dotenv(Path(__file__).resolve().parent / ".env")

api_key = os.getenv("DEEPSEEK_API_KEY")

if not api_key:
    raise RuntimeError("未找到 DeepSeek API Key，请检查 .env 文件")

# 初始化 DeepSeek 客户端
client = OpenAI(
    api_key=api_key,
    base_url=os.getenv(
        "DEEPSEEK_BASE_URL",
        "https://api.deepseek.com"
    ),
    timeout=60
)

print("正在连接 DeepSeek API...")

response = client.chat.completions.create(
    model=os.getenv("DEEPSEEK_MODEL", "deepseek-chat"),
    messages=[
        {
            "role": "system",
            "content": "你是一名专业的日中字幕译者，请将日语翻译为自然流畅的简体中文，只输出译文。"
        },
        {
            "role": "user",
            "content": "今日は来てくれてありがとうございます。"
        }
    ],
    stream=False
)

print("DeepSeek API 调用成功！")
print("原文：今日は来てくれてありがとうございます。")
print("译文：" + response.choices[0].message.content)

if response.usage:
    print("输入 Token：", response.usage.prompt_tokens)
    print("输出 Token：", response.usage.completion_tokens)
    print("总计 Token：", response.usage.total_tokens)