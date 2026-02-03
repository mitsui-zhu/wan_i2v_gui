import time
import requests

REGION_BASE = {
    "cn-beijing": "https://dashscope.aliyuncs.com",
    "sg": "https://dashscope-intl.aliyuncs.com",
    "us-virginia": "https://dashscope-us.aliyuncs.com",
}

def build_headers(api_key: str) -> dict:
    return {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
        "X-DashScope-Async": "enable",
        "X-DashScope-DataInspection": '{"input":"disable","output":"disable"}',
    }

def create_task(api_key: str, region: str, payload: dict) -> tuple[int, dict | str, dict]:
    url = REGION_BASE[region] + "/api/v1/services/aigc/video-generation/video-synthesis"
    headers = build_headers(api_key)
    r = requests.post(url, headers=headers, json=payload, timeout=60)
    try:
        return r.status_code, r.json(), dict(r.headers)
    except Exception:
        return r.status_code, r.text, dict(r.headers)

def poll_task(api_key: str, region: str, task_id: str, interval_sec: int = 15, max_wait_sec: int = 900) -> tuple[int, dict | str, dict]:
    url = REGION_BASE[region] + f"/api/v1/tasks/{task_id}"
    headers = {"Authorization": f"Bearer {api_key}"}

    t0 = time.time()
    last = None
    while True:
        r = requests.get(url, headers=headers, timeout=30)
        try:
            data = r.json()
        except Exception:
            data = r.text

        last = (r.status_code, data, dict(r.headers))

        if isinstance(data, dict):
            status = data.get("output", {}).get("task_status")
            if status in ("SUCCEEDED", "FAILED", "CANCELED", "UNKNOWN"):
                return last

        if time.time() - t0 > max_wait_sec:
            return last

        time.sleep(interval_sec)

def extract_video_url(result_json: dict) -> str | None:
    # 文档示例：result.output.video_url  [oai_citation:8‡阿里云帮助中心](https://help.aliyun.com/zh/model-studio/image-to-video-api-reference)
    out = result_json.get("output", {})
    v = out.get("video_url")
    if isinstance(v, str) and v.strip():
        return v.strip()
    return None

def download_video(video_url: str, out_path: str) -> None:
    r = requests.get(video_url, timeout=300)
    r.raise_for_status()
    with open(out_path, "wb") as f:
        f.write(r.content)