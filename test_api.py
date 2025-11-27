import asyncio
import aiohttp
import json
import base64
import os

# ================= 配置区域 =================
# 1. 填入你的 API Key
API_KEY = "AIzaSyDN4POtM6wz977QFkiANNfRVP6JtD-XLLQ"

# 2. 填入地址 (官方: https://generativelanguage.googleapis.com)
# 如果是第三方中转，填: https://api.你的中转商.com
BASE_URL = "https://generativelanguage.googleapis.com"

# 3. 模型名称
MODEL_NAME = "Gemini-3-Pro-Image-Preview"
# ===========================================

async def test_google_imagen():
    # 去除 URL 尾部斜杠
    base = BASE_URL.rstrip("/")
    url = f"{base}/v1beta/models/{MODEL_NAME}:predict?key={API_KEY}"
    
    print(f"🚀 正在请求: {url}")
    print(f"🎨 提示词: A futuristic banana city, cyberpunk style")

    payload = {
        "instances": [{"prompt": "A futuristic banana city, cyberpunk style"}],
        "parameters": {
            "sampleCount": 1,
            "aspectRatio": "1:1"
        }
    }

    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(url, json=payload, headers={"Content-Type": "application/json"}) as resp:
                print(f"📡 HTTP 状态码: {resp.status}")
                
                if resp.status != 200:
                    text = await resp.text()
                    print(f"❌ 请求失败，返回内容:\n{text}")
                    return

                data = await resp.json()
                # print(f"🔍 原始返回数据: {json.dumps(data, indent=2)}") # 调试时可取消注释

                # 解析逻辑 (同插件代码)
                predictions = data.get("predictions", [])
                if not predictions:
                    print("❌ 返回了空结果 (可能被安全策略拦截)")
                    return

                first_pred = predictions[0]
                b64_image = first_pred.get("bytesBase64Encoded", "")
                if not b64_image:
                     b64_image = first_pred.get("image", {}).get("bytesBase64Encoded", "")
                
                if b64_image:
                    print(f"✅ 获取成功! 图片数据长度: {len(b64_image)}")
                    
                    # 尝试保存图片验证
                    with open("test_result.png", "wb") as f:
                        f.write(base64.b64decode(b64_image))
                    print("💾 图片已保存为 test_result.png，请查看。")
                else:
                    print("❌ 未找到 Base64 图片数据")

    except Exception as e:
        print(f"💥 发生异常: {e}")

if __name__ == "__main__":
    if API_KEY == "你的_GOOGLE_API_KEY":
        print("❌ 请先编辑脚本文件，填入你的 API KEY！")
    else:
        # Windows 下 asyncio 策略调整
        if os.name == 'nt':
            asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        asyncio.run(test_google_imagen())