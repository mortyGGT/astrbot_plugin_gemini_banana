import aiohttp
import json
import base64
from astrbot.api.all import *

@register("gemini_banana", "MortyGGT", "调用Gemini/Imagen模型进行文生图和图生图，支持第三方接口", "1.1.0")
class GeminiBananaPlugin(Star):
    def __init__(self, context: Context, config: dict = None):
        super().__init__(context)
        self.config = config or {}
        
        # --- 读取配置 ---
        self.api_key = self.config.get("api_key", "")
        # 默认为官方地址，如果用户填了第三方地址，则使用用户的
        self.base_url = self.config.get("base_url", "https://generativelanguage.googleapis.com")
        # 默认模型，用户提到的 nano banana pro 可在这里配置，或者默认使用 imagen-3.0
        self.model = self.config.get("model", "imagen-3.0-generate-001")
        
        # 去除 base_url 结尾的斜杠
        if self.base_url.endswith("/"):
            self.base_url = self.base_url[:-1]

    # --- 辅助函数：发送 API 请求 ---
    async def _call_api(self, prompt: str, image_base64: str = None, aspect_ratio: str = "1:1"):
        """
        统一处理 API 请求。
        注意：Google 的生图 API (Imagen) 通常路径为 v1beta/models/{model}:predict
        """
        url = f"{self.base_url}/v1beta/models/{self.model}:predict?key={self.api_key}"
        
        headers = {
            "Content-Type": "application/json"
        }

        # 构建请求体
        # Google Imagen 3 标准协议
        instance = {"prompt": prompt}
        
        # 如果有图片 (图生图)，具体参数取决于模型支持的协议。
        # 这里适配 Google Vertex/Gemini 的常见图生图格式 (imageInput)
        if image_base64:
            instance["image"] = {"bytesBase64Encoded": image_base64}
        
        payload = {
            "instances": [instance],
            "parameters": {
                "sampleCount": 1,
                "aspectRatio": aspect_ratio
            }
        }

        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(url, headers=headers, json=payload, timeout=60) as response:
                    if response.status != 200:
                        error_text = await response.text()
                        return None, f"API 请求失败: HTTP {response.status} - {error_text}"
                    
                    data = await response.json()
                    
                    # 解析返回结果
                    # 官方 Imagen 格式通常在 predictions[0].bytesBase64Encoded 或 mimeType 结构中
                    predictions = data.get("predictions", [])
                    if not predictions:
                        return None, "API 返回了空的结果，可能是触发了安全拦截。"
                    
                    first_pred = predictions[0]
                    
                    # 处理 Base64 图片数据
                    b64_image = first_pred.get("bytesBase64Encoded", "")
                    if not b64_image:
                        # 尝试另一种可能的结构 (Struct)
                        b64_image = first_pred.get("image", {}).get("bytesBase64Encoded", "")
                        
                    if not b64_image:
                         return None, f"无法解析图片数据，原始返回: {str(first_pred)[:100]}..."

                    return b64_image, None

        except Exception as e:
            return None, f"发生网络错误: {str(e)}"

    # --- 指令：文生图 ---
    @filter.command("banana")
    async def banana_handler(self, event: AstrMessageEvent, text: str = ""):
        """
        Gemini 生图插件帮助
        """
        yield event.plain_result("🍌 Gemini Banana 生图插件\n"
                                 "1. 文生图: /banana draw <提示词>\n"
                                 "2. 图生图: /banana img <提示词> (需附带图片)")

    @filter.command("banana draw")
    async def text_to_image(self, event: AstrMessageEvent, text: str):
        """
        文生图指令
        """
        if not text:
            yield event.plain_result("❌ 请输入提示词，例如：/banana draw 一只在吃香蕉的猫")
            return

        if not self.api_key:
            yield event.plain_result("❌ 未配置 API Key，请在控制台设置。")
            return

        yield event.plain_result(f"🎨 正在请求 Google {self.model} 绘图：{text} ...")

        image_b64, error = await self._call_api(prompt=text)

        if error:
            yield event.plain_result(f"❌ 绘图失败: {error}")
        else:
            # 将 Base64 转为 BytesIO 以发送
            # AstrBot 支持直接发送 URL 或本地路径，这里如果想直接发 Base64 
            # 建议先转存或使用框架的 image 构造器（视具体 AstrBot 版本支持情况）
            # 这里假设 AstrBot 能够处理 file url 或者我们需要保存临时文件
            
            # 为了通用性，构建 Chain
            chain = MessageChain().message(f"✅ 绘图完成: {text}").image(base64_data=image_b64)
            yield event.chain_result(chain)

    # --- 指令：图生图 ---
    @filter.command("banana img")
    async def image_to_image(self, event: AstrMessageEvent, text: str):
        """
        图生图指令 (需要回复图片或消息中包含图片)
        """
        if not self.api_key:
            yield event.plain_result("❌ 未配置 API Key。")
            return
            
        # 1. 获取图片对象
        target_msg_obj = event.message_obj
        
        # 如果是回复消息，且回复的消息里有图
        if event.message_obj.type == "reply":
            # AstrBot 的 reply 逻辑视适配器而定，这里尝试获取上下文中的引用
            # 如果 AstrBot 版本较新，可以直接从 event.get_reply_message() 获取
            pass 
            
        # 遍历消息链寻找图片
        img_url = None
        for component in target_msg_obj.message:
            if isinstance(component, Image):
                img_url = component.url
                break
        
        # 如果当前消息没图，检查是否回复了带图消息 (逻辑依赖具体适配器，这里做通用处理)
        # 简化处理：要求用户必须在发指令时带图
        
        if not img_url:
            yield event.plain_result("❌ 未检测到图片。请在发送指令时附带图片，或回复一张图片。")
            return
            
        if not text:
            text = "Make it look like a banana style" # 默认提示词

        yield event.plain_result(f"🎨 正在基于参考图绘图...")

        # 2. 下载图片并转 Base64
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(img_url) as resp:
                    if resp.status != 200:
                        yield event.plain_result("❌ 无法下载参考图片。")
                        return
                    img_data = await resp.read()
                    base64_str = base64.b64encode(img_data).decode('utf-8')
        except Exception as e:
            yield event.plain_result(f"❌ 图片处理失败: {e}")
            return

        # 3. 调用 API
        image_b64, error = await self._call_api(prompt=text, image_base64=base64_str)

        if error:
            yield event.plain_result(f"❌ 绘图失败: {error}")
        else:
            chain = MessageChain().message("✅ 图生图完成").image(base64_data=image_b64)
            yield event.chain_result(chain)