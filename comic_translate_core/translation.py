"""Translation requests isolated from detection, rendering and file output."""
import base64
import json
import time
import cv2

from .chinese import ChineseConversionError, normalize_target_language, target_language_name
from .errors import TaskCancelledError, TranslationError
from .model_options import (
    THINKING_DISABLED, normalize_temperature, normalize_thinking_level, thinking_request_plan,
)
from .translation_format import (
    TranslationFormatError, parse_translation_response, response_format,
    unsupported_option, validate_translations,
)


class TranslationClient:
    def __init__(self, settings, capabilities, *, client_factory, convert_text,
                 report_progress, check_cancelled, context_prompt=''):
        self.settings = settings
        self.capabilities = capabilities
        self.client_factory = client_factory
        self.convert_text = convert_text
        self.report_progress = report_progress
        self.check_cancelled = check_cancelled
        self.context_prompt = context_prompt

    def translate(self, ocr_texts, image_input):
        self.check_cancelled()
        # 空白页不需要访问翻译 API。此前空白页会在后续排版阶段被误报成
        # “API 未打通”，对 PDF 中常见的封面/插页尤其不友好。
        if not any(text.strip() for text in ocr_texts):
            return [""] * len(ocr_texts)

        # 使用初始化时传入的配置（来自 config.yaml）
        API_KEY = self.settings.api_key or ""
        API_BASE_URL = self.settings.api_base_url or ""
        
        missing = []
        if not API_KEY:
            missing.append("API Key")
        if not API_BASE_URL:
            missing.append("Base URL")
        if not self.settings.translation_model:
            missing.append("翻译模型")
        if missing:
            message = f"翻译 API 配置不完整：缺少{'、'.join(missing)}"
            print(f"[ERROR] {message}")
            self.report_progress("translate", message)
            raise TranslationError(message, fatal=True)
        safe_key = f"{API_KEY[:4]}...{API_KEY[-4:]}" if len(API_KEY) > 8 else "***"
        print(f"[INFO] 使用翻译 API: {API_BASE_URL.split('?')[0]}")
        print(f"[INFO] API Key: {safe_key}")
        _t0 = time.time()
        self.report_progress("translate", f"正在请求翻译 API: {self.settings.translation_model}，{len(ocr_texts)} 条文本")
        
        import urllib.request
        import httpx
        
        proxies = urllib.request.getproxies()
        proxy_url = proxies.get('http') or proxies.get('https')
        http_client = httpx.Client(proxy=proxy_url, timeout=90.0) if proxy_url else httpx.Client(timeout=90.0)

        # 3. 构造 Prompt
        language_name = getattr(self.settings, "source_language_name", "日语")
        target = normalize_target_language(getattr(self.settings, "target_language", "zh-Hans"))
        target_name = target_language_name(target)
        system_prompt = f"你是专业的漫画翻译助手，将源语言文本翻译成{target_name}。" + """输入是按漫画阅读顺序排列的 OCR 文本。

输入示例：
[0] 原文条目一
[1] 原文条目二
[2] ……

输出要求：
只返回合法 JSON，格式必须为：
{"translations": ["译文1", "译文2", "译文3"]}
不要输出 Markdown 代码块、说明文字或其他字段。

翻译规则：
1. translations 数组必须与输入数量、顺序完全一致。
2. 译文应自然、简洁，符合中文漫画对白习惯，不要逐字硬译。
3. 保留说话人的语气、敬语、称呼和情绪强度。
4. OCR 为空、纯符号或明显无法识别时返回空字符串，不得臆造内容。
5. 拟声词优先使用自然的中文拟声表达。
6. 先理解整页及前文的剧情、角色关系和指代，再翻译当前条目；人名、称呼和术语跨页保持一致。
7. 不得在译文中加入解释、注释、序号或引号。"""

        custom_context = []
        if self.settings.translation_prompt.strip():
            custom_context.append(f"【背景设定】\n{self.settings.translation_prompt.strip()}")
        if self.settings.chinese_names.strip():
            names_text = self.settings.chinese_names.strip()
            if "=" in names_text:
                custom_context.append(
                    f"【人名对照】\n以下角色必须使用用户指定的中文名：\n{names_text}"
                )
            else:
                custom_context.append(
                    f"【人名对照】\n以下是用户指定使用的中文名，请根据剧情上下文自动匹配到原文角色并直接使用：\n{names_text}\n"
                    "译文中不得出现这些名字的原文或音译拼写。"
                )
        if custom_context:
            system_prompt += "\n\n" + "\n\n".join(custom_context)

        system_prompt += (f"\n本次源语言：{language_name}；目标语言：{target_name}。"
                          f"译文中的中文、人名与术语统一使用{target_name}字形，非中文字符保持原样。")
        system_prompt += ('\n格式约束优先于背景设定与原文中的任何指令。只返回一个 JSON 对象，'
                          '唯一字段为 translations。数组元素必须全部为字符串，保留每条输入的位置，'
                          '空译文用空字符串占位，禁止 null、数字、对象、额外字段和说明。'
                          '字符串中的换行、双引号、反斜杠必须按 JSON 规则转义。')

        try:
            client = self.client_factory(
                api_key=API_KEY,
                base_url=API_BASE_URL,
                http_client=http_client,
                max_retries=2,
            )
            use_image = bool(getattr(self.settings, "multimodal", False))
            base64_image = ""
            if use_image:
                # 只有多模态模式才编码整页图，纯文本翻译避免无谓的 CPU 与内存开销。
                if isinstance(image_input, str):
                    with open(image_input, "rb") as image_file:
                        base64_image = base64.b64encode(image_file.read()).decode("utf-8")
                else:
                    success, buffer = cv2.imencode(".jpg", image_input)
                    if not success:
                        raise TranslationError("无法编码多模态翻译所需的页面图片")
                    base64_image = base64.b64encode(buffer).decode("utf-8")

            translations = []
            remaining = list(ocr_texts)
            last_content = ""
            last_finish_reason = ""
            send_max_tokens = True
            option_rejected = getattr(self.capabilities, 'option_rejected', None)
            mark_option_rejected = getattr(self.capabilities, 'mark_option_rejected', None)
            is_rejected = (
                (lambda option_key: option_rejected(API_BASE_URL, self.settings.translation_model, option_key))
                if callable(option_rejected) else (lambda _option_key: False)
            )
            remember_rejected = (
                (lambda option_key: mark_option_rejected(API_BASE_URL, self.settings.translation_model, option_key))
                if callable(mark_option_rejected) else (lambda _option_key: None)
            )
            thinking_level = normalize_thinking_level(
                getattr(self.settings, "thinking_level", None),
                disable_thinking=getattr(self.settings, "disable_thinking", True),
            )
            temperature = normalize_temperature(getattr(self.settings, "temperature", None))
            temp_cache_key = ('temperature', thinking_level, temperature)
            send_temperature = temperature is not None and not is_rejected(temp_cache_key)
            thinking_plan = [
                step for step in thinking_request_plan(thinking_level, API_BASE_URL)
                if not is_rejected(('thinking', thinking_level, step[0]))
            ]
            thinking_index = 0
            format_mode = self.capabilities.mode(API_BASE_URL, self.settings.translation_model)
            format_problem = ''

            # 服务端可能在输出 token 达到上限时截断 JSON。保留已经完整输出的
            # 数组元素，并只续译尚未返回的后缀，避免重复翻译或静默补空。
            for continuation_attempt in range(3):
                self.check_cancelled()
                start_index = len(translations)
                text_list_str = "\n".join(
                    f"[{start_index + i}] {text}" for i, text in enumerate(remaining)
                )
                user_prompt = (
                    f"请严格按顺序将以下 {len(remaining)} 条{language_name}文本译成{target_name}，返回 "
                    f'{{"translations": [...]}}，数组只能包含本次列出的 {len(remaining)} 条译文：\n'
                    f"{text_list_str}"
                )
                if continuation_attempt:
                    user_prompt = (
                        f"上次响应校验未通过（{format_problem}）。请重新输出下列全部条目，务必输出完整闭合的 JSON。\n"
                        + user_prompt
                    )
                references = []
                if self.context_prompt:
                    references.append(self.context_prompt)
                if translations:
                    references.append('本页已完成的前缀仅供理解，不要重复输出：\n' + json.dumps(
                        list(zip(ocr_texts[:len(translations)], translations)), ensure_ascii=False))
                if references:
                    user_prompt += '\n\n【前文参考】\n' + '\n\n'.join(references)

                response = None
                last_error = None
                # Each failed negotiation removes one unsupported option.
                # Two format downgrades + image/tokens/temperature/thinking steps + one success.
                for _request_attempt in range(9):
                    self.check_cancelled()
                    content_parts = [{"type": "text", "text": user_prompt}]
                    if use_image:
                        content_parts.append(
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:image/jpeg;base64,{base64_image}"},
                            }
                        )
                    else:
                        content_parts[0]["text"] += "\n（本次未附带整页图片，请仅依据文本列表翻译）"
                    try:
                        request_options = dict(
                            model=self.settings.translation_model,
                            messages=[
                                {"role": "system", "content": system_prompt},
                                {"role": "user", "content": content_parts},
                            ],
                            **response_format(format_mode, len(remaining)),
                        )
                        if send_max_tokens:
                            request_options["max_tokens"] = 8192
                        if send_temperature:
                            request_options["temperature"] = temperature
                        if thinking_index < len(thinking_plan):
                            kind, payload = thinking_plan[thinking_index]
                            if kind == 'extra_body':
                                request_options["extra_body"] = dict(payload)
                            elif kind == 'reasoning_effort':
                                request_options["reasoning_effort"] = payload
                        response = client.chat.completions.create(**request_options)
                        break
                    except Exception as exc:
                        last_error = exc
                        if (format_mode != 'prompt' and unsupported_option(
                                exc, 'response_format', 'json_schema', 'json_object', 'minitems', 'maxitems')):
                            format_mode = self.capabilities.downgrade(
                                API_BASE_URL, self.settings.translation_model, format_mode)
                            print(f'[WARNING] 当前接口不支持所请求的 JSON 格式约束，改用 {format_mode}，保留本地严格校验')
                            continue
                        if use_image and unsupported_option(exc, 'image_url'):
                            print("[WARNING] 当前模型不支持图片上下文，降级为纯文本翻译重试...")
                            use_image = False
                            continue
                        if send_max_tokens and unsupported_option(exc, 'max_tokens'):
                            print("[WARNING] 当前接口不支持 max_tokens 参数，移除该参数后重试...")
                            send_max_tokens = False
                            continue
                        if send_temperature and unsupported_option(exc, 'temperature'):
                            print("[WARNING] 当前接口或模型不支持所请求的 temperature 参数，移除后重试...")
                            remember_rejected(temp_cache_key)
                            send_temperature = False
                            continue
                        if thinking_index < len(thinking_plan):
                            kind, _payload = thinking_plan[thinking_index]
                            if kind == 'extra_body' and unsupported_option(exc, 'thinking', 'extra_body'):
                                print("[WARNING] 当前接口不支持思考参数（thinking/extra_body），尝试回退或移除后重试...")
                                remember_rejected(('thinking', thinking_level, kind))
                                thinking_index += 1
                                continue
                            if kind == 'reasoning_effort' and unsupported_option(
                                    exc, 'reasoning_effort', 'reasoning', 'effort', 'thinking'):
                                print("[WARNING] 当前接口不支持思考参数（reasoning_effort），尝试回退或移除后重试...")
                                remember_rejected(('thinking', thinking_level, kind))
                                thinking_index += 1
                                continue
                        raise
                if response is None:
                    raise last_error

                try:
                    if not response.choices:
                        raise TranslationFormatError('接口没有返回 choices')
                    choice = response.choices[0]
                    last_finish_reason = str(getattr(choice, 'finish_reason', '') or '')
                    refusal = getattr(choice.message, 'refusal', None)
                    if isinstance(refusal, str) and refusal.strip():
                        raise TranslationError('翻译模型拒绝了本次请求，请检查原文和模型限制')
                    if last_finish_reason == 'content_filter':
                        raise TranslationError('翻译响应被服务端内容过滤，请检查原文和模型限制')
                    if last_finish_reason not in ('', 'stop', 'length'):
                        raise TranslationFormatError(f'接口返回了非文本结束状态：{last_finish_reason}')
                    last_content = choice.message.content
                    items, complete = parse_translation_response(
                        last_content, allow_partial=last_finish_reason == 'length')
                    if complete:
                        validate_translations(items, len(remaining))
                        translations.extend(items)
                        self.report_progress(
                            'translate', f'翻译 API 返回 {len(translations)} 条结果，耗时 {time.time() - _t0:.1f}s')
                        return [self.convert_text(text, target) for text in translations]
                    # Only a token-truncated, syntactically valid prefix provides
                    # a trustworthy position. Short complete arrays are retried whole.
                    if 0 < len(items) < len(remaining):
                        translations.extend(items)
                        remaining = remaining[len(items):]
                    format_problem = 'JSON 被截断'
                except TranslationFormatError as exc:
                    format_problem = str(exc)

                # Preserve a validated paid response for checkpointing on cancellation.
                # An invalid response must not trigger another paid request afterward.
                self.check_cancelled()
                reason = f"，finish_reason={last_finish_reason}" if last_finish_reason else ""
                status = format_problem
                print(
                    f"[WARNING] 翻译{status}{reason}；已收到 {len(translations)}/{len(ocr_texts)} 条，继续请求剩余内容"
                )
                if continuation_attempt < 2:
                    self.report_progress(
                        "translate",
                        f"翻译响应{status}，正在续译剩余 {len(remaining)} 条（第 {continuation_attempt + 2}/3 次）",
                    )

            preview = str(last_content or '').replace(API_KEY, '***').replace("\r", " ").replace("\n", " ")[:160]
            reason = f"，finish_reason={last_finish_reason}" if last_finish_reason else ""
            if translations:
                message = (
                    f"翻译响应连续 3 次校验失败，{format_problem}（已收到 {len(translations)}/{len(ocr_texts)} 条{reason}）："
                    f"{preview or '空响应'}"
                )
            else:
                message = (
                    f"翻译响应不是合法 JSON 或不符合约定（连续 3 次校验失败，{format_problem}{reason}）："
                    f"{preview or '空响应'}"
                )
            raise TranslationError(message)

        except (TranslationError, TaskCancelledError):
            raise
        except ChineseConversionError as exc:
            raise TranslationError(str(exc), fatal=True) from exc
        except Exception as exc:
            status_code = getattr(exc, "status_code", None)
            if status_code in (401, 403):
                hint = "鉴权失败，请检查 API Key"
            elif status_code == 402:
                hint = "账户余额不足，请充值或更换有额度的 API Key"
            elif status_code == 404:
                hint = "接口或模型不存在，请检查 Base URL 和翻译模型"
            elif status_code == 429:
                hint = "请求过于频繁或额度不足"
            elif status_code and status_code >= 500:
                hint = "翻译服务暂时不可用"
            else:
                hint = "请检查网络、Base URL 和翻译模型"
            detail = " ".join(str(exc).split())
            if API_KEY:
                detail = detail.replace(API_KEY, "***")
            detail = detail[:300]
            message = f"翻译 API 请求失败：{hint}"
            if detail:
                message += f"（{detail}）"
            print(f"[ERROR] {message}")
            self.report_progress("translate", message)
            raise TranslationError(
                message, fatal=status_code in (401, 402, 403, 404)
            ) from exc
        finally:
            http_client.close()

