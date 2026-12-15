import streamlit as st
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ExifTags
from pyzbar.pyzbar import decode
import easyocr
from fpdf import FPDF
from datetime import datetime, timedelta
import pytz
import re
import urllib.parse
import urllib.request
import tempfile
import os
import random

# 設定手機版友善介面
st.set_page_config(page_title="USHIO UIT-201 智慧巡檢系統", page_icon="🔦", layout="centered")

# 隱藏 Streamlit 預設右上角工具列與右下角浮水印，讓畫面更像專屬 App
hide_streamlit_style = """
<style>
#MainMenu {visibility: hidden;}
header {visibility: hidden;}
footer {visibility: hidden;}
.stDeployButton {display:none;}
[data-testid="stToolbar"] {visibility: hidden !important;}
[data-testid="manage-app-button"] {display: none !important;}
</style>
"""
st.markdown(hide_streamlit_style, unsafe_allow_html=True)

# 1. 自動下載繁體中文字型 (思源黑體)
FONT_PATH = "NotoSansTC-Regular.ttf"
@st.cache_resource
def ensure_chinese_font():
    if not os.path.exists(FONT_PATH):
        ttf_url = "https://raw.githubusercontent.com/notofonts/noto-cjk/main/Sans/Variable/TTF/NotoSansCJKtc-VF.ttf"
        try:
            urllib.request.urlretrieve(ttf_url, FONT_PATH)
        except Exception:
            pass
    return os.path.exists(FONT_PATH)

has_font = ensure_chinese_font()

# 2. 初始化 OCR 模型
@st.cache_resource
def load_ocr():
    return easyocr.Reader(['en'], gpu=False)

reader = load_ocr()

def get_tw_time(offset_seconds=0):
    tz = pytz.timezone('Asia/Taipei')
    return datetime.now(tz) + timedelta(seconds=offset_seconds)

# 讀取照片 EXIF 原始拍攝時間（若無則回傳系統當下台灣時間）
def get_photo_capture_time(image_pil):
    try:
        exif_data = image_pil._getexif()
        if exif_data:
            for tag_id, value in exif_data.items():
                tag_name = ExifTags.TAGS.get(tag_id, tag_id)
                if tag_name == "DateTimeOriginal" and isinstance(value, str):
                    # EXIF 時間格式通常為 "YYYY:MM:DD HH:MM:SS"
                    dt_obj = datetime.strptime(value, "%Y:%m:%d %H:%M:%S")
                    return dt_obj.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        pass
    return get_tw_time().strftime("%Y-%m-%d %H:%M:%S")

# 3. Demo 專用：即時繪製逼真的 UIT-201 液晶螢幕模擬照
def create_mock_uit201_photo(value, pos_label):
    img = Image.new("RGB", (600, 420), color=(45, 50, 58))
    draw = ImageDraw.Draw(img)
    draw.rectangle([30, 20, 570, 390], outline=(80, 90, 100), width=4)
    draw.text((40, 35), "USHIO  ULTRAVIOLET RADIOMETER  UIT-201", fill=(220, 225, 230))
    draw.rectangle([50, 80, 550, 280], fill=(168, 192, 160), outline=(30, 35, 30), width=6)
    
    try:
        big_font = ImageFont.truetype(FONT_PATH, 95) if has_font else ImageFont.load_default()
        small_font = ImageFont.truetype(FONT_PATH, 26) if has_font else ImageFont.load_default()
    except Exception:
        big_font = ImageFont.load_default()
        small_font = ImageFont.load_default()
        
    draw.text((75, 95), "365nm  MEAS", fill=(35, 50, 35), font=small_font)
    draw.text((110, 145), f"{value:.1f}", fill=(20, 30, 20), font=big_font)
    draw.text((415, 225), "mW/cm2", fill=(35, 50, 35), font=small_font)
    
    draw.ellipse([120, 310, 180, 360], fill=(0, 110, 190))
    draw.ellipse([270, 310, 330, 360], fill=(70, 75, 80))
    draw.ellipse([420, 310, 480, 360], fill=(190, 60, 50))
    draw.text((40, 395), f"DEMO MOCK CAPTURE - {pos_label}", fill=(150, 160, 170))
    return img

# 4. 抗反光影像辨識
def extract_uv_value(image_pil):
    img_np = np.array(image_pil)
    gray = cv2.cvtColor(img_np, cv2.COLOR_RGB2GRAY)
    clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(gray)
    blurred = cv2.GaussianBlur(enhanced, (5, 5), 0)
    thresh = cv2.adaptiveThreshold(blurred, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 10)
    
    detected_numbers = []
    for processed_img in [enhanced, thresh]:
        results = reader.readtext(processed_img, allowlist='0123456789.')
        for (_, text, _) in results:
            clean_text = text.replace('..', '.')
            matches = re.findall(r'\d+\.\d+|\d+', clean_text)
            for m in matches:
                try:
                    val = float(m)
                    if 0 < val < 9999:
                        detected_numbers.append(val)
                except ValueError:
                    pass
    return max(detected_numbers) if detected_numbers else 0.0

# 5. 產出繁體中文 PDF 報告
def generate_pdf_report(machine_id, inspector, records, avg_val, uniformity, min_irradiance_spec, min_uniformity_spec, is_pass):
    pdf = FPDF()
    pdf.add_page()
    
    if has_font:
        pdf.add_font("NotoTC", "", FONT_PATH)
        font_family = "NotoTC"
    else:
        font_family = "Helvetica"

    if os.path.exists("ushio_logo.png"):
        pdf.image("ushio_logo.png", x=10, y=10, w=45)
        pdf.set_xy(60, 12)
    else:
        pdf.set_fill_color(0, 64, 152)
        pdf.set_text_color(255, 255, 255)
        pdf.set_font("Helvetica", "B", 20)
        pdf.cell(48, 14, "USHIO", fill=True, align="C")
        pdf.set_text_color(0, 0, 0)
        pdf.set_xy(62, 10)

    pdf.set_font(font_family, "", 16)
    pdf.cell(95, 8, "UV 照度巡檢檢測報告", ln=True)
    pdf.set_x(62)
    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(100, 100, 100)
    pdf.cell(95, 5, "UV Irradiance Inspection Report | Model: UIT-201", ln=True)
    pdf.set_text_color(0, 0, 0)

    pdf.set_xy(162, 10)
    if is_pass:
        pdf.set_fill_color(220, 245, 225)
        pdf.set_draw_color(0, 150, 60)
        pdf.set_text_color(0, 150, 60)
        status_text = "PASS"
    else:
        pdf.set_fill_color(255, 225, 225)
        pdf.set_draw_color(210, 30, 30)
        pdf.set_text_color(210, 30, 30)
        status_text = "FAIL"
        
    pdf.set_line_width(0.8)
    pdf.set_font("Helvetica", "B", 18)
    pdf.cell(38, 14, status_text, border=1, fill=True, align="C")
    
    pdf.set_draw_color(0, 0, 0)
    pdf.set_text_color(0, 0, 0)
    pdf.set_line_width(0.2)
    pdf.ln(18)

    pdf.set_font(font_family, "", 10)
    report_time = get_tw_time().strftime("%Y-%m-%d %H:%M:%S")
    pdf.cell(95, 8, f" 設備編號 (Equipment ID)：{machine_id}", border=1)
    pdf.cell(95, 8, f" 報告產出時間：{report_time}", border=1, ln=True)
    pdf.cell(95, 8, f" 量測人員 (Inspector)：{inspector}", border=1)
    pdf.cell(95, 8, f" 量測儀器型號：USHIO UIT-201", border=1, ln=True)
    pdf.cell(95, 8, f" 照度允收標準：>= {min_irradiance_spec:.1f} mW/cm²", border=1)
    pdf.cell(95, 8, f" 均勻度允收標準：>= {min_uniformity_spec:.1f} %", border=1, ln=True)
    pdf.ln(5)

    pdf.set_fill_color(235, 240, 248)
    pdf.cell(42, 9, "量測點位", border=1, fill=True, align="C")
    pdf.cell(52, 9, "現場拍攝時間", border=1, fill=True, align="C")
    pdf.cell(48, 9, "實測照度 (mW/cm²)", border=1, fill=True, align="C")
    pdf.cell(48, 9, "單點判定", border=1, fill=True, align="C", ln=True)

    for pos, data in records.items():
        val = data["value"]
        point_pass = val >= min_irradiance_spec
        pdf.cell(42, 8, pos, border=1, align="C")
        pdf.cell(52, 8, data["time"], border=1, align="C")
        pdf.cell(48, 8, f"{val:.2f}", border=1, align="C")
        
        if point_pass:
            pdf.set_text_color(0, 140, 50)
            pdf.cell(48, 8, "PASS (合格)", border=1, align="C", ln=True)
        else:
            pdf.set_text_color(210, 30, 30)
            pdf.cell(48, 8, "FAIL (低於標準)", border=1, align="C", ln=True)
        pdf.set_text_color(0, 0, 0)

    pdf.ln(4)

    pdf.set_fill_color(245, 245, 245)
    pdf.cell(95, 10, f" 五點平均照度：{avg_val:.2f} mW/cm²", border=1, fill=True, align="C")
    uni_status = "合格" if uniformity >= min_uniformity_spec else "未達標"
    if uniformity < min_uniformity_spec:
        pdf.set_text_color(210, 30, 30)
    pdf.cell(95, 10, f" 照度均勻度 (Min/Max)：{uniformity:.1f} % ({uni_status})", border=1, fill=True, align="C", ln=True)
    pdf.set_text_color(0, 0, 0)
    pdf.ln(6)

    pdf.cell(0, 8, "現場量測影像紀錄 (附拍攝時間戳記)：", ln=True)
    x_positions = [10, 75, 140, 10, 75]
    y_start = pdf.get_y()
    temp_files = []

    for idx, (pos, data) in enumerate(records.items()):
        if data["image"] is not None:
            tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".jpg")
            data["image"].save(tmp.name, format="JPEG", quality=75)
            temp_files.append(tmp.name)

            row = idx // 3
            x = x_positions[idx]
            y = y_start + (row * 52)

            pdf.image(tmp.name, x=x, y=y, w=56, h=40)
            pdf.set_xy(x, y + 41)
            pdf.set_font(font_family, "", 8)
            short_pos = pos.split(" ")[0]
            time_only = data['time'].split(' ')[1]
            pdf.cell(56, 5, f"{short_pos}: {data['value']:.2f} ({time_only})", align="C")

    pdf_bytes = bytes(pdf.output())
    for f in temp_files:
        if os.path.exists(f):
            os.remove(f)
    return pdf_bytes

# ================= 手機端 UI 介面 =================
st.markdown("### 🔦 USHIO UIT-201 智慧巡檢系統")

positions = ["中央 (Center)", "左上 (Top-Left)", "右上 (Top-Right)", "左下 (Bottom-Left)", "右下 (Bottom-Right)"]
if "records" not in st.session_state:
    st.session_state.records = {p: {"value": 0.0, "time": "", "image": None, "done": False} for p in positions}
if "machine_id" not in st.session_state:
    st.session_state.machine_id = ""
if "demo_mock_img" not in st.session_state:
    st.session_state.demo_mock_img = None
if "demo_mock_val" not in st.session_state:
    st.session_state.demo_mock_val = 0.0

# 業務展示專用快捷面板
with st.expander("🎯 【業務展示專用】無實機/條碼一鍵模擬工具", expanded=True):
    st.caption("向客戶解說時，可使用下方按鈕快速模擬現場動作，亦可直接開啟手機相機實拍：")
    d1, d2, d3 = st.columns(3)
    with d1:
        if st.button("1. 模擬掃描條碼", use_container_width=True):
            st.session_state.machine_id = "UV-OVEN-LINE01"
            st.toast("✅ 已模擬掃描條碼：UV-OVEN-LINE01")
            st.rerun()
    with d2:
        if st.button("2. 一鍵填滿(PASS)", use_container_width=True):
            st.session_state.machine_id = st.session_state.machine_id or "UV-OVEN-LINE01"
            sample_vals = [125.4, 118.2, 121.0, 116.8, 119.5]
            for idx, p in enumerate(positions):
                v = sample_vals[idx]
                t = get_tw_time(offset_seconds=idx * 8).strftime("%Y-%m-%d %H:%M:%S")
                st.session_state.records[p] = {
                    "value": v,
                    "time": t,
                    "image": create_mock_uit201_photo(v, p.split(" ")[0]),
                    "done": True
                }
            st.toast("🎉 已模擬完成 5 點量測 (PASS 情境)")
            st.rerun()
    with d3:
        if st.button("3. 模擬異常(FAIL)", use_container_width=True):
            st.session_state.machine_id = st.session_state.machine_id or "UV-OVEN-LINE01"
            sample_vals = [124.0, 115.5, 118.2, 112.0, 82.3]
            for idx, p in enumerate(positions):
                v = sample_vals[idx]
                t = get_tw_time(offset_seconds=idx * 8).strftime("%Y-%m-%d %H:%M:%S")
                st.session_state.records[p] = {
                    "value": v,
                    "time": t,
                    "image": create_mock_uit201_photo(v, p.split(" ")[0]),
                    "done": True
                }
            st.toast("🚨 已模擬完成 5 點量測 (FAIL 異常情境)")
            st.rerun()

# 步驟 1：設備資訊與條碼掃描
st.subheader("1️⃣ 設備資訊與條碼掃描")
c1, c2 = st.columns([2, 1])
with c1:
    machine_input = st.text_input("設備編號 (掃碼自動帶入)", value=st.session_state.machine_id, placeholder="請掃描條碼或輸入編號")
    st.session_state.machine_id = machine_input
with c2:
    inspector = st.text_input("量測人員", value="陳工程師")

s1, s2 = st.columns(2)
with s1:
    min_irradiance_spec = st.number_input("照度最低標準 (mW/cm²)", min_value=0.0, value=100.0, step=5.0)
with s2:
    min_uniformity_spec = st.number_input("均勻度最低標準 (%)", min_value=0.0, max_value=100.0, value=85.0, step=1.0)

with st.expander("📷 開啟手機後鏡頭掃描 QR Code / 條碼"):
    barcode_img = st.file_uploader("點擊下方按鈕直接開啟相機（預設後鏡頭）掃描條碼", type=["jpg", "jpeg", "png"], key="barcode_cam")
    if barcode_img:
        img = Image.open(barcode_img)
        decoded_objs = decode(img)
        if decoded_objs:
            scanned_code = decoded_objs[0].data.decode("utf-8")
            st.session_state.machine_id = scanned_code
            st.success(f"✅ 掃描成功：{scanned_code}")
            st.rerun()
        else:
            st.warning("⚠️ 未偵測到條碼，請調整焦距重拍。")

st.divider()

# 步驟 2：五點位量測
st.subheader("2️⃣ 五點位量測 (中央 + 四角落)")

status_cols = st.columns(5)
for idx, p in enumerate(positions):
    short_name = p.split(" ")[0]
    if st.session_state.records[p]["done"]:
        val = st.session_state.records[p]["value"]
        if val >= min_irradiance_spec:
            status_cols[idx].success(f"✅ {short_name}")
        else:
            status_cols[idx].error(f"⚠️ {short_name}")
    else:
        status_cols[idx].info(f"⬜ {short_name}")

current_pos = st.selectbox("選擇目前量測位置：", positions)

if st.button(f"📸 模擬拍攝【{current_pos}】螢幕畫面 (無實機演練用)"):
    mock_val = round(random.uniform(112.0, 128.0), 1)
    st.session_state.demo_mock_img = create_mock_uit201_photo(mock_val, current_pos.split(" ")[0])
    st.session_state.demo_mock_val = mock_val

cam_photo = st.file_uploader(
    f"📷 點擊下方「Browse files」→ 選「相機(預設後鏡頭)」實拍【{current_pos}】",
    type=["jpg", "jpeg", "png"],
    key=f"cam_{current_pos}"
)

active_img = None
detected_val = 0.0
capture_time = ""

if cam_photo:
    raw_img = Image.open(cam_photo)
    capture_time = get_photo_capture_time(raw_img)
    active_img = raw_img.copy()
    active_img.thumbnail((800, 800))
    st.image(active_img, caption="已拍攝之 UIT-201 螢幕畫面", use_container_width=True)
    with st.spinner("抗反光濾鏡處理與 AI 辨識中..."):
        detected_val = extract_uv_value(active_img)
elif st.session_state.demo_mock_img is not None:
    active_img = st.session_state.demo_mock_img
    detected_val = st.session_state.demo_mock_val
    capture_time = get_tw_time().strftime("%Y-%m-%d %H:%M:%S")
    st.image(active_img, caption="模擬拍攝之 UIT-201 螢幕畫面", use_container_width=True)

if active_img is not None:
    st.info(f"🕒 拍攝時間：{capture_time}")

    confirmed_val = st.number_input(
        f"AI 辨識讀值 (可手動微調) mW/cm²：",
        min_value=0.0, max_value=9999.0, value=float(detected_val), step=0.1, format="%.2f"
    )

    if confirmed_val >= min_irradiance_spec:
        st.success(f"單點判定：PASS (符合 >= {min_irradiance_spec} 標準)")
    else:
        st.error(f"單點判定：FAIL (低於 {min_irradiance_spec} 標準)")

    if st.button(f"💾 確認並儲存【{current_pos}】", type="primary", use_container_width=True):
        st.session_state.records[current_pos] = {
            "value": confirmed_val,
            "time": capture_time,
            "image": active_img,
            "done": True
        }
        st.session_state.demo_mock_img = None
        st.rerun()

st.divider()

# 步驟 3：判定結果與 PDF 報告輸出
st.subheader("3️⃣ 判定結果與 PDF 報告輸出")

done_count = sum(1 for p in positions if st.session_state.records[p]["done"])
st.progress(done_count / 5, text=f"已完成進度：{done_count} / 5 點")

values = [st.session_state.records[p]["value"] for p in positions if st.session_state.records[p]["done"]]
if values:
    avg_val = sum(values) / len(values)
    uniformity = (min(values) / max(values) * 100) if max(values) > 0 else 0

    m1, m2 = st.columns(2)
    m1.metric("五點平均照度", f"{avg_val:.2f} mW/cm²")
    m2.metric("照度均勻度", f"{uniformity:.1f} %")

if done_count == 5:
    if not st.session_state.machine_id:
        st.error("⚠️ 請先在上方填寫或掃描「設備編號」才能產生報告！")
    else:
        all_points_pass = all(v >= min_irradiance_spec for v in values)
        uniformity_pass = uniformity >= min_uniformity_spec
        overall_pass = all_points_pass and uniformity_pass

        if overall_pass:
            st.success("🎉 綜合判定結果：【PASS 合格】")
        else:
            st.error("🚨 綜合判定結果：【FAIL 不合格】請檢查燈管狀態或量測位置")

        pdf_data = generate_pdf_report(
            st.session_state.machine_id,
            inspector,
            st.session_state.records,
            avg_val,
            uniformity,
            min_irradiance_spec,
            min_uniformity_spec,
            overall_pass
        )
        status_tag = "PASS" if overall_pass else "FAIL"
        file_name = f"USHIO_UV_{st.session_state.machine_id}_{status_tag}_{get_tw_time().strftime('%Y%m%d_%H%M')}.pdf"

        st.download_button(
            label="📥 1. 下載中文 PDF 檢測報告 (可直接預覽與分享)",
            data=pdf_data,
            file_name=file_name,
            mime="application/pdf",
            type="primary",
            use_container_width=True
        )

        summary_text = (
            f"【USHIO UV 照度巡檢報告】\n"
            f"設備編號：{st.session_state.machine_id}\n"
            f"綜合判定：{status_tag}\n"
            f"平均照度：{avg_val:.2f} mW/cm²\n"
            f"均勻度：{uniformity:.1f}%\n"
            f"檢測時間：{get_tw_time().strftime('%Y-%m-%d %H:%M')}\n"
            f"(詳細五點數據與現場照片請見附件 PDF)"
        )
        encoded_text = urllib.parse.quote(summary_text)
        encoded_subject = urllib.parse.quote(f"[{status_tag}] USHIO UV巡檢報告 - {st.session_state.machine_id}")

        st.markdown("##### 📤 2. 傳送報告至 LINE / Email")
        c1, c2 = st.columns(2)
        with c1:
            st.link_button("🟢 傳送摘要至 LINE", f"https://line.me/R/msg/text/?{encoded_text}", use_container_width=True)
        with c2:
            st.link_button("✉️ 透過 Email 寄出", f"mailto:?subject={encoded_subject}&body={encoded_text}", use_container_width=True)

        if st.button("🔄 重置所有數據 (準備下一場展示)", use_container_width=True):
            st.session_state.records = {p: {"value": 0.0, "time": "", "image": None, "done": False} for p in positions}
            st.session_state.machine_id = ""
            st.session_state.demo_mock_img = None
            st.rerun()
