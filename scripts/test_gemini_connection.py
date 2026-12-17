import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import errors


def main() -> int:
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    model = os.getenv("GEMINI_MODEL", "").strip() or "gemini-3.8-flash"

    if not api_key:
        print("Lỗi: Hãy cấu hình GEMINI_API_KEY hợp lệ trong .env.", file=sys.stderr)
        return 1

    try:
        with genai.Client(api_key=api_key) as client:
            interaction = client.interactions.create(
                model=model,
                input="Hãy giải thích API là gì bằng tiếng Việt trong đúng 2 câu.",
            )
            if not interaction.output_text:
                print("Lỗi: Gemini không trả về nội dung văn bản.", file=sys.stderr)
                return 1
            print(interaction.output_text)
    except errors.APIError as error:
        messages = {
            400: "Request không hợp lệ. Kiểm tra API key và cấu hình model.",
            401: "Xác thực thất bại. Kiểm tra GEMINI_API_KEY.",
            403: "Truy cập bị từ chối. Kiểm tra quyền của API key và model.",
            404: "Không tìm thấy model hoặc endpoint. Kiểm tra GEMINI_MODEL.",
            429: "Đã vượt quota hoặc giới hạn request. Kiểm tra quota và thử lại sau.",
            500: "Gemini gặp lỗi máy chủ. Thử lại sau.",
            503: "Gemini tạm thời không khả dụng. Thử lại sau.",
        }
        message = messages.get(error.code, "Request tới Gemini thất bại.")
        # Không in exception hoặc response gốc vì có thể chứa thông tin nhạy cảm.
        print(f"Lỗi API: {message}", file=sys.stderr)
        return 1
    except Exception:
        print(
            "Lỗi kết nối hoặc SDK. Kiểm tra mạng, cấu hình và phiên bản google-genai.",
            file=sys.stderr,
        )
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
