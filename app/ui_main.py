import os
import sys
import subprocess
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QLineEdit, QTextEdit,
    QFileDialog, QMessageBox, QComboBox,
    QGroupBox, QFormLayout, QSpinBox, QCheckBox
)

from .config_store import load_config, save_config
from .run_io import create_run_dir, save_json, append_text, copy_asset
from .utils import file_to_data_url, clamp_int
from .dashscope_i2v_client import create_task, poll_task, extract_video_url, download_video

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Wan 2.6 图生视频（I2V）")

        self.cfg = load_config()
        self.img_path: str | None = None

        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)

        # ===== API Key & Region =====
        g_cfg = QGroupBox("配置")
        f_cfg = QFormLayout(g_cfg)

        self.ed_api = QLineEdit()
        self.ed_api.setEchoMode(QLineEdit.Password)
        self.ed_api.setText((self.cfg.get("api_key", "") or "").strip())

        btn_toggle = QPushButton("显示/隐藏")
        btn_toggle.clicked.connect(self.toggle_api_visibility)

        row_key = QHBoxLayout()
        row_key.addWidget(self.ed_api)
        row_key.addWidget(btn_toggle)
        w_key = QWidget()
        w_key.setLayout(row_key)

        self.cb_region = QComboBox()
        self.cb_region.addItems(["cn-beijing", "sg", "us-virginia"])
        self.cb_region.setCurrentText(self.cfg.get("region", "cn-beijing"))

        f_cfg.addRow("API Key", w_key)
        f_cfg.addRow("地域（Region）", self.cb_region)
        layout.addWidget(g_cfg)

        # ===== Input: Image / Audio URL =====
        g_in = QGroupBox("输入")
        v_in = QVBoxLayout(g_in)

        row_img = QHBoxLayout()
        self.lb_img = QLabel("未选择图片")
        btn_pick_img = QPushButton("选择首帧图片")
        btn_pick_img.clicked.connect(self.pick_image)
        row_img.addWidget(self.lb_img)
        row_img.addWidget(btn_pick_img)
        v_in.addLayout(row_img)

        self.preview = QLabel("图片预览")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumHeight(180)
        self.preview.setStyleSheet("border: 1px solid #999;")
        v_in.addWidget(self.preview)

        self.ed_audio_url = QLineEdit()
        self.ed_audio_url.setText((self.cfg.get("audio_url", "") or "").strip())
        self.ed_audio_url.setPlaceholderText("可选：填入可访问的音频 URL；留空则自动配音/音效")

        v_in.addWidget(QLabel("audio_url（可选）"))
        v_in.addWidget(self.ed_audio_url)

        layout.addWidget(g_in)

        # ===== Prompt =====
        g_prompt = QGroupBox("提示词")
        f_prompt = QFormLayout(g_prompt)

        self.ed_prompt = QTextEdit()
        self.ed_prompt.setPlainText(self.cfg.get("prompt", "参考首帧图片，生成一个节奏感强的都市涂鸦少年说唱场景，夜晚铁路桥下，电影感光影。"))

        self.ed_neg = QTextEdit()
        self.ed_neg.setPlainText(self.cfg.get("negative_prompt", "低分辨率、错误、最差质量、低质量、残缺、多余的手指、比例不良、画面模糊、噪点、水印、Logo"))

        f_prompt.addRow("prompt", self.ed_prompt)
        f_prompt.addRow("negative_prompt（可选）", self.ed_neg)
        layout.addWidget(g_prompt)

        # ===== Parameters (all exposed) =====
        g_param = QGroupBox("参数（全部可配置）")
        f_param = QFormLayout(g_param)

        self.cb_model = QComboBox()
        self.cb_model.addItems(["wan2.6-i2v-flash", "wan2.6-i2v", "wan2.5-i2v-preview"])
        self.cb_model.setCurrentText(self.cfg.get("model", "wan2.6-i2v-flash"))
        self.cb_model.currentTextChanged.connect(self.on_model_changed)

        self.cb_resolution = QComboBox()
        self.cb_resolution.addItems(["720P", "1080P"])
        self.cb_resolution.setCurrentText(self.cfg.get("resolution", "720P"))

        self.sp_duration = QSpinBox()
        self.sp_duration.setRange(2, 15)
        self.sp_duration.setValue(int(self.cfg.get("duration", 10)))

        self.cb_prompt_extend = QCheckBox("prompt_extend")
        self.cb_prompt_extend.setChecked(bool(self.cfg.get("prompt_extend", True)))

        self.cb_shot_type = QComboBox()
        self.cb_shot_type.addItems(["single", "multi"])
        self.cb_shot_type.setCurrentText(self.cfg.get("shot_type", "multi"))

        self.cb_audio = QCheckBox("audio（仅 flash 支持；取消=无声）")
        self.cb_audio.setChecked(bool(self.cfg.get("audio", True)))

        self.cb_watermark = QCheckBox("watermark（右下角 AI 生成）")
        self.cb_watermark.setChecked(bool(self.cfg.get("watermark", False)))

        self.ed_seed = QLineEdit()
        self.ed_seed.setText(str(self.cfg.get("seed", "")))
        self.ed_seed.setPlaceholderText("可选：0~2147483647（留空=随机）")

        f_param.addRow("model", self.cb_model)
        f_param.addRow("resolution", self.cb_resolution)
        f_param.addRow("duration（秒）", self.sp_duration)
        f_param.addRow("", self.cb_prompt_extend)
        f_param.addRow("shot_type", self.cb_shot_type)
        f_param.addRow("", self.cb_audio)
        f_param.addRow("", self.cb_watermark)
        f_param.addRow("seed（可选）", self.ed_seed)

        layout.addWidget(g_param)

        # ===== Run =====
        g_run = QGroupBox("运行与输出")
        v_run = QVBoxLayout(g_run)

        row_out = QHBoxLayout()
        self.lb_out = QLabel("默认输出到桌面：WanVideoRuns")
        row_out.addWidget(self.lb_out)
        row_out.addStretch(1)
        v_run.addLayout(row_out)

        row_btn = QHBoxLayout()
        self.btn_run = QPushButton("开始生成视频（异步）")
        self.btn_run.clicked.connect(self.run_generate)
        self.btn_open = QPushButton("打开输出文件夹")
        self.btn_open.setEnabled(False)
        self.btn_open.clicked.connect(self.open_last_run_dir)

        row_btn.addWidget(self.btn_run)
        row_btn.addWidget(self.btn_open)
        row_btn.addStretch(1)
        v_run.addLayout(row_btn)

        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(180)
        v_run.addWidget(self.log)

        layout.addWidget(g_run)

        self.last_run_dir: Path | None = None
        self.resize(980, 980)

        QTimer.singleShot(200, self.ensure_api_key_hint)
        self.on_model_changed(self.cb_model.currentText())

    def toast(self, msg: str):
        self.log.append(msg)

    def toggle_api_visibility(self):
        self.ed_api.setEchoMode(QLineEdit.Normal if self.ed_api.echoMode() == QLineEdit.Password else QLineEdit.Password)

    def ensure_api_key_hint(self):
        if not self.ed_api.text().strip():
            QMessageBox.information(self, "提示", "请先粘贴 DashScope API Key。")

    def default_output_base(self) -> Path:
        return Path.home() / "Desktop" / "WanVideoRuns"

    def open_folder(self, path: str):
        try:
            if sys.platform.startswith("darwin"):
                subprocess.run(["open", path])
            elif os.name == "nt":
                os.startfile(path)  # type: ignore
            else:
                subprocess.run(["xdg-open", path])
        except Exception:
            pass

    def open_last_run_dir(self):
        if self.last_run_dir and self.last_run_dir.exists():
            self.open_folder(str(self.last_run_dir))

    def pick_image(self):
        p, _ = QFileDialog.getOpenFileName(
            self, "选择首帧图片", str(Path.home()),
            "Images (*.png *.jpg *.jpeg *.webp *.bmp);;All files (*.*)"
        )
        if not p:
            return
        self.img_path = p
        self.lb_img.setText(Path(p).name)
        try:
            pix = QPixmap(p)
            if not pix.isNull():
                self.preview.setPixmap(pix.scaledToHeight(180, Qt.SmoothTransformation))
        except Exception:
            self.preview.setText("无法预览")

    def on_model_changed(self, model: str):
        # duration 约束：wan2.6 系列 2~15；wan2.5 preview 5/10（这里简单限制为 2~15，但会在校验处兜底）
        # audio 参数：文档说明 wan2.6-i2v-flash 支持显式 audio=false 生成无声视频。 [oai_citation:13‡阿里云帮助中心](https://help.aliyun.com/zh/model-studio/image-to-video-api-reference)
        if model == "wan2.6-i2v-flash":
            self.cb_audio.setEnabled(True)
        else:
            # 非 flash：不暴露 audio 控制（仍可通过 audio_url 走有声/自动配音）
            self.cb_audio.setEnabled(False)

    def validate_inputs(self):
        api_key = self.ed_api.text().strip()
        if not api_key:
            raise ValueError("请先粘贴 API Key。")

        if not self.img_path:
            raise ValueError("请先选择首帧图片。")

        prompt = self.ed_prompt.toPlainText().strip()
        neg = self.ed_neg.toPlainText().strip()
        model = self.cb_model.currentText().strip()
        region = self.cb_region.currentText().strip()

        resolution = self.cb_resolution.currentText().strip()
        duration = int(self.sp_duration.value())
        prompt_extend = bool(self.cb_prompt_extend.isChecked())
        shot_type = self.cb_shot_type.currentText().strip()
        audio = bool(self.cb_audio.isChecked())
        watermark = bool(self.cb_watermark.isChecked())

        # seed 校验
        seed_text = self.ed_seed.text().strip()
        seed = None
        if seed_text:
            try:
                seed = int(seed_text)
            except Exception:
                raise ValueError("seed 必须是整数或留空。")
            if not (0 <= seed <= 2147483647):
                raise ValueError("seed 取值范围为 0~2147483647。")

        # duration 校验：wan2.6-i2v-flash / wan2.6-i2v 为 2~15 整数。 [oai_citation:14‡AlibabaCloud](https://www.alibabacloud.com/help/en/model-studio/image-to-video-api-reference?utm_source=chatgpt.com)
        if model in ("wan2.6-i2v-flash", "wan2.6-i2v"):
            if not (2 <= duration <= 15):
                raise ValueError("wan2.6 模型 duration 必须在 2~15 秒。")
            if resolution not in ("720P", "1080P"):
                raise ValueError("wan2.6 模型 resolution 仅支持 720P/1080P。")
        elif model == "wan2.5-i2v-preview":
            if duration not in (5, 10):
                raise ValueError("wan2.5-i2v-preview 的 duration 只能是 5 或 10。")
        # shot_type 生效条件：仅当 prompt_extend=true 时生效。 [oai_citation:15‡阿里云帮助中心](https://help.aliyun.com/zh/model-studio/image-to-video-api-reference)
        if shot_type == "multi" and not prompt_extend:
            raise ValueError('shot_type=multi 需要 prompt_extend=true。')

        audio_url = self.ed_audio_url.text().strip()

        return {
            "api_key": api_key,
            "region": region,
            "model": model,
            "prompt": prompt,
            "negative_prompt": neg,
            "resolution": resolution,
            "duration": duration,
            "prompt_extend": prompt_extend,
            "shot_type": shot_type,
            "audio": audio,
            "audio_url": audio_url,
            "watermark": watermark,
            "seed": seed,
            "img_path": self.img_path,
        }

    def make_payload(self, p: dict, img_data_url: str) -> dict:
        inp = {
            "prompt": p["prompt"],
            "img_url": img_data_url,  # img_url 支持 Base64 data URL  [oai_citation:16‡阿里云帮助中心](https://help.aliyun.com/zh/model-studio/image-to-video-api-reference)
        }
        if p["negative_prompt"]:
            inp["negative_prompt"] = p["negative_prompt"]
        if p["audio_url"]:
            inp["audio_url"] = p["audio_url"]

        params = {
            "resolution": p["resolution"],
            "duration": p["duration"],
            "prompt_extend": p["prompt_extend"],
            "shot_type": p["shot_type"],
            "watermark": p["watermark"],
        }

        # audio：仅 wan2.6-i2v-flash 支持显式控制；文档说明 audio=false 即使传 audio_url 也会无声。 [oai_citation:17‡阿里云帮助中心](https://help.aliyun.com/zh/model-studio/image-to-video-api-reference)
        if p["model"] == "wan2.6-i2v-flash":
            params["audio"] = p["audio"]

        if p["seed"] is not None:
            params["seed"] = p["seed"]

        return {"model": p["model"], "input": inp, "parameters": params}

    def run_generate(self):
        try:
            p = self.validate_inputs()
        except Exception as e:
            QMessageBox.critical(self, "无法开始", str(e))
            return

        # 自动记住配置
        self.cfg.update({
            "api_key": p["api_key"],
            "region": p["region"],
            "model": p["model"],
            "prompt": p["prompt"],
            "negative_prompt": p["negative_prompt"],
            "resolution": p["resolution"],
            "duration": p["duration"],
            "prompt_extend": p["prompt_extend"],
            "shot_type": p["shot_type"],
            "audio": p["audio"],
            "audio_url": p["audio_url"],
            "watermark": p["watermark"],
            "seed": p["seed"] if p["seed"] is not None else "",
        })
        save_config(self.cfg)

        out_base = self.default_output_base()
        run_dir = create_run_dir(str(out_base))
        self.last_run_dir = run_dir
        self.btn_open.setEnabled(True)

        http_log = run_dir / "http.log"

        self.toast(f"输出目录：{run_dir}")
        copy_asset(run_dir, p["img_path"])

        try:
            # img_url 用 Base64 data URL
            self.toast("准备 img_url（Base64）...")
            img_data_url = file_to_data_url(p["img_path"])

            payload = self.make_payload(p, img_data_url)
            save_json(run_dir / "request.json", payload)

            self.toast("创建任务（POST video-synthesis）...")
            code, resp, headers = create_task(p["api_key"], p["region"], payload)
            append_text(http_log, f"POST create status={code}\nheaders={headers}\n\n")

            if not isinstance(resp, dict):
                save_json(run_dir / "response_create_raw.json", {"raw": resp})
                raise RuntimeError("创建任务返回非 JSON，请查看 response_create_raw.json / http.log")

            save_json(run_dir / "response_create.json", resp)

            task_id = resp.get("output", {}).get("task_id")
            task_status = resp.get("output", {}).get("task_status")
            self.toast(f"task_id={task_id} status={task_status}")

            if not task_id:
                raise RuntimeError("未获取到 task_id，请查看 response_create.json")

            self.toast("轮询任务（GET /api/v1/tasks/{task_id}，建议间隔 15s）...")
            code2, resp2, headers2 = poll_task(p["api_key"], p["region"], task_id, interval_sec=15, max_wait_sec=900)
            append_text(http_log, f"GET poll status={code2}\nheaders={headers2}\n\n")

            if not isinstance(resp2, dict):
                save_json(run_dir / "response_poll_raw.json", {"raw": resp2})
                raise RuntimeError("轮询返回非 JSON，请查看 response_poll_raw.json / http.log")

            save_json(run_dir / "response.json", resp2)

            status2 = resp2.get("output", {}).get("task_status")
            self.toast(f"最终状态：{status2}")

            if status2 != "SUCCEEDED":
                # FAILED/UNKNOWN/CANCELED 等信息在 response.json 里
                QMessageBox.warning(self, "任务未成功", f"最终状态：{status2}\n请查看：{run_dir}/response.json")
                self.open_folder(str(run_dir))
                return

            video_url = extract_video_url(resp2)
            if not video_url:
                QMessageBox.warning(self, "缺少 video_url", f"任务成功但未返回 video_url。\n请查看：{run_dir}/response.json")
                self.open_folder(str(run_dir))
                return

            self.toast("下载视频（MP4）...")
            out_mp4 = str(run_dir / "result.mp4")
            download_video(video_url, out_mp4)
            self.toast(f"已保存：{out_mp4}")

            QMessageBox.information(self, "完成", f"视频已生成并保存到：\n{run_dir}")
            self.open_folder(str(run_dir))

        except Exception as e:
            self.toast(f"ERROR: {e}")
            QMessageBox.critical(self, "失败", f"{e}\n\n请求与日志已保存到：\n{run_dir}")
            self.open_folder(str(run_dir))