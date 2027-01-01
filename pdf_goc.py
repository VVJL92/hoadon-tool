# -*- coding: utf-8 -*-
"""
Tải PDF GỐC của người bán từ trang tra cứu của nhà cung cấp hóa đơn điện tử, dựa vào thông tin có sẵn trong file XML.

- Danh sách nhà cung cấp nằm trong file nha_cung_cap.json cạnh tool (tool tự tạo lần đầu; sửa được bằng tay).
- Mỗi nhà cung cấp có một "cách tải". Giai đoạn 1 hỗ trợ tự động (không captcha): MISA, BKAV, M-invoice, iPOS.
  VNPT, EasyInvoice, Viettel, HT cần người dùng giải captcha: làm ở giai đoạn sau, hiện ghi trạng thái "Cần captcha".
- Các hàm get_* chạy trong luồng trình duyệt của tool (Worker), nhận một trang Playwright và trả về nội dung PDF (bytes).
- Không bao giờ tự giải captcha.
"""
import io, os, re, json, zipfile, base64, unicodedata, socket, uuid
from concurrent.futures import ThreadPoolExecutor
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urlparse

CFG_VER = 2                                                # bản 5: thêm VN-Invoice, HILO, FAST, Thế Giới Di Động
BAN = 5                                                    # số bản của phần PDF gốc (dang-cap-nhat.bat tự tăng khi phát hành)
AUTO = {"misa", "bkav", "minvoice", "ipos", "vninvoice", "hilo"}                 # tải tự động, không cần captcha
CAPTCHA = {"vnpt", "easyinvoice", "viettel", "ht", "petrolimex", "fast", "tgdd"}           # cần người dùng giải captcha (giai đoạn 2, 3)
TEN_NGAN = {"misa": "MISA", "bkav": "BKAV", "minvoice": "M-invoice", "ipos": "iPOS", "vnpt": "VNPT", "easyinvoice": "EasyInvoice", "viettel": "Viettel", "ht": "HT", "petrolimex": "Petrolimex", "fptshop": "FPT Shop",
            "vninvoice": "VN-Invoice", "hilo": "HILO", "fast": "FAST", "tgdd": "Thế Giới Di Động"}
CACH_TAI = {"0101243150": "misa", "0101360697": "bkav", "0106026495": "minvoice", "0104789847": "ipos",
            "0100684378": "vnpt", "0105987432": "easyinvoice", "0100109106": "viettel", "0315638251": "ht",
            "0101352495": "vninvoice", "0106713804": "hilo", "0100727825": "fast", "0306731335": "tgdd"}

# Danh sách 139 tổ chức cung cấp giải pháp HĐĐT (Tổng cục Thuế, cập nhật 12/11/2026): [MST, tên, trang tra cứu, MST khác in trên PDF]
NCC_139 = [
    ["0314743623", "Công ty TNHH Công nghệ Vĩnh Hy", "https://ehoadondientu.com/Tracuu.aspx", ""],
    ["0104128565", "Công ty TNHH Hệ thống thông tin FPT", "https://tracuuhoadon.fpt.com.vn", ""],
    ["0102519041", "Công ty Cổ phần Công nghệ tin học EFY Việt Nam", "https://ihoadon.vn/kiem-tra/?lang=vn", ""],
    ["0105987432", "Công ty Cổ phần Đầu tư công nghệ và thương mại Softdreams", "https://<MST người bán>hd.easyinvoice.com.vn", ""],
    ["0302999571", "Công ty TNHH L.C.S", "", ""],
    ["0313963672", "Công ty TNHH Soft Ware KK VAT", "", ""],
    ["0105232093", "Công ty Cổ phần CyberLotus", "https://tracuuhoadon1.xcyber.vn/ | https://tracuuhoadon2.xcyber.vn/", ""],
    ["0311942758", "Công ty TNHH Giải pháp công nghệ Ngô Gia Phát", "", ""],
    ["0302712571", "Công ty Cổ phần Mắt Bão", "https://matbao.in/tra-cuu-hoa-don", ""],
    ["0103930279", "Công ty Cổ phần công nghệ thẻ Nacencomm", "", ""],
    ["0105844836", "Công ty Cổ phần Megabiz Việt Nam", "http://tracuu.vinvoice.vn", ""],
    ["0312483391", "Công ty TNHH Công nghệ LCD Việt Nam", "", ""],
    ["0101243150", "Công ty Cổ phần MISA", "https://www.meinvoice.vn/tra-cuu/", ""],
    ["0106026495", "Công ty TNHH Hóa đơn điện tử M-INVOICE", "https://tracuuhoadon.minvoice.com.vn", ""],
    ["0313906508", "Công ty Cổ phần Phát triển công nghệ Nguyễn Minh", "", ""],
    ["0101300842", "Công ty TNHH Phát triển công nghệ Thái Sơn", "https://einvoice.vn/tra-cuu", ""],
    ["0306784030", "Công ty TNHH Máy tính và truyền thông công nghệ kết nối", "https://ehoadon.online/einvoice/lookup", ""],
    ["0200638946", "Công ty Cổ phần công nghệ số và in đồ họa", "https://oinvoice.vn/tracuu/", ""],
    ["0312303803", "Công ty TNHH Win Tech Solution", "", ""],
    ["0100109106", "Tập đoàn Công nghiệp - Viễn thông quân đội", "https://vinvoice.viettel.vn/utilities/invoice-search", ""],
    ["0102454468", "Công ty Cổ phần Công nghệ thông tin Đông Nam Á", "", ""],
    ["0105937449", "Công ty Cổ phần hóa đơn điện tử New-Invoice", "", ""],
    ["0108516079", "Công ty Cổ phần Giải pháp phần mềm 3A", "", ""],
    ["0100686209", "Tổng công ty Viễn thông MobiFone", "", ""],
    ["0101360697", "Công ty Cổ phần BKAV", "https://van.ehoadon.vn/TCHD", ""],
    ["0101162173", "Công ty Cổ phần phát triển phần mềm ASIA", "https://asiainvoice.vn/tra-cuu", ""],
    ["0401486901", "Công ty Cổ phần thương mại Visnam", "", ""],
    ["0200784873", "Công ty Cổ phần Thiết bị điện - Điện tử Bách Khoa", "", ""],
    ["0100684378", "Tập Đoàn Bưu chính viễn thông Việt Nam", "https://<MST người bán>-tt78.vnpt-invoice.com.vn/Portal/Index | https://<MST người bán>.vnpt-invoice.com.vn", "0106869738"],
    ["0106713804", "Công ty Cổ phần dịch vụ T-VAN HILO", "https://tracuuhddt78.hilo.com.vn/", ""],
    ["0314209362", "Công ty Cổ phần Minh Khang Group", "", ""],
    ["0101352495", "Công ty Cổ phần Giải pháp hóa đơn điện tử Việt Nam", "", ""],
    ["0102182292", "Công ty Cổ phần giải pháp thanh toán Việt Nam", "", ""],
    ["0106870211", "Công ty Cổ phần ICORP", "http://tracuu.vietinvoice.vn", ""],
    ["0104614692", "Công ty Cổ phần đầu tư và công nghệ idocNet", "https://hoadontvan.com/TraCuu", ""],
    ["0309612872", "Công ty Cổ phần chữ ký số VI NA", "https://tracuuhd.smartsign.com.vn/", ""],
    ["0309478306", "Công ty Cổ phần TS24", "", ""],
    ["0315298333", "Công ty TNHH Hóa đơn điện tử TCT", "", ""],
    ["0303609305", "Công ty TNHH Tin học Tia lửa Việt", "https://ihoadondientu.com/Tra-cuu", ""],
    ["0100727825", "Công ty Cổ phần phần mềm quản lý doanh nghiệp", "https://invoice.fast.com.vn/tra-cuu/", ""],
    ["0315467091", "Công ty TNHH ACCONLINE.VN", "", ""],
    ["0315638251", "Công ty Cổ phần công nghệ hóa đơn điện tử HT", "https://laphoadon.htinvoice.vn/TraCuu", ""],
    ["0105958921", "Công ty Cổ phần công nghệ ITT", "", ""],
    ["0302431595", "Công ty TNHH PA Việt Nam", "", ""],
    ["0103018807", "Công ty Cổ phần tích hợp công nghệ VNISC", "", ""],
    ["0106820789", "Công ty TNHH Giải pháp hóa đơn điện tử My – Invoice", "https://tracuu.hoadondientuvn.info/#/tracuuhoadon/tracuu", ""],
    ["0310151055", "Công ty Cổ phần Chứng số An toàn", "", ""],
    ["0303430876", "Công ty Cổ phần công nghệ San Phú", "", ""],
    ["0301452923", "Công ty TNHH Giấy vi tính Liên Sơn", "", ""],
    ["0314185087", "Công ty TNHH Thương Mại dịch vụ Online VI NA", "", ""],
    ["0100687474", "Công ty Cổ phần dịch vụ viễn thông và in Bưu điện", "https://hoadondientu-ptp.vn/tra-cuu/", ""],
    ["0400462489", "Công ty TNHH Tuần Châu", "https://e-invoicetuanchau.com/Tra-cuu", ""],
    ["3500456910", "Công ty TNHH Minh Thư", "https://hoadonminhthuvungtau.com/Tra-cuu", ""],
    ["0104908371", "Công ty Cổ phần phát triển công nghệ ACMAN", "https://hoadondientu.acman.vn/tra-cuu/hoa-don.html", ""],
    ["0315191291", "Công ty TNHH Tư vấn thương mại Trí Việt Luật", "http://hoadonsovn.evat.vn/", ""],
    ["0313844107", "Công ty TNHH Đầu tư Hòn Ngọc Việt", "", ""],
    ["0311622035", "Công ty TNHH Dịch vụ Trí Việt Luật", "", ""],
    ["0106361479", "Công ty Cổ phần truyền số liệu Việt Nam", "", ""],
    ["0312270160", "Công ty TNHH NC9 Việt Nam", "", ""],
    ["0104493085", "Công ty Cổ phần giải pháp First Trust", "", ""],
    ["0101289966", "Công ty TNHH Phần mềm Nhân Hòa", "https://tracuu.e-hoadon.cloud/", ""],
    ["0303211948", "Công ty TNHH Kế toán và tư vấn V.L.C", "", ""],
    ["0101622374", "Công ty Cổ phần Công nghệ và giải pháp Tâm Việt", "", ""],
    ["0310768095", "Công ty TNHH Dịch vụ phần mềm AVSE", "", ""],
    ["0312961577", "Công ty TNHH MTV in Bến Thành", "", ""],
    ["0313950909", "Công ty TNHH ZAMO", "", ""],
    ["0311928954", "Công ty Cổ phần công nghệ VIETINFO", "", ""],
    ["0103770970", "Công ty Cổ phần phát triển phần mềm và công nghệ Bitware", "", ""],
    ["0305142231", "Công ty Cổ phần phần mềm Rosy", "", ""],
    ["3702037020", "Công ty TNHH MTV thương mại dịch vụ Trần Đình Tùng", "https://trandinhtung.evat.vn/", ""],
    ["0101925883", "Công ty TNHH Tổng công ty Công nghệ và Giải pháp CMC", "", ""],
    ["0316642395", "Công ty TNHH Công nghệ và tư vấn Phương Nam", "", ""],
    ["0315194912", "Công ty TNHH Dịch vụ kế toán - Tư vấn thuế TTL", "", ""],
    ["0315983667", "Công ty Cô phần Công nghệ Phát triển hóa đơn điện tử Việt Nam", "", ""],
    ["0310926922", "Công ty TNHH Phần mềm kế toán và dịch vụ thủ tục thuế Sài Gòn", "https://invoice.ehcm.vn/#TraCuu", ""],
    ["0101010702", "Công ty Cổ phần Phần mềm Thăng Long", "", ""],
    ["0102720409", "Công ty Cổ phần Hóa đơn điện tử TIG Thăng Long", "", ""],
    ["0314058603", "Công ty TNHH Viễn thông Đông Sài Gòn", "", ""],
    ["0301448733", "Công ty Cổ phần Tin học Lạc Việt", "https://accnet.vn/tra-cuu-hoa-don-dien-tu", ""],
    ["0313253288", "Công ty Cổ phần Công nghệ TADU", "https://tracuu.autoinvoice.vn/", ""],
    ["0309889835", "Công ty Cổ phần Công nghệ UNIT", "", ""],
    ["0202029650", "Công ty Cổ phần phát triển và ứng dụng phần mềm Bách Khoa", "https://hdbk.pmbk.vn/tra-cuu-hoa-don", ""],
    ["0108971656", "Công ty Cổ phần My Software", "", ""],
    ["0312942260", "Công ty TNHH Công nghệ HT Sài Gòn", "", ""],
    ["1201496252", "Công ty TNHH WEBCASH Việt Nam", "", ""],
    ["0303549303", "Công ty TNHH Phần mềm và Tư vấn Kim Tự Tháp", "https://e-invoices.vn/User/Search", ""],
    ["0311914694", "Công ty TNHH Phần mềm BRB", "", ""],
    ["0312617990", "Công ty TNHH Nhóm Mây", "", ""],
    ["0109282176", "Công ty Cổ phần Hóa đơn điện tử VININVOICE", "", ""],
    ["0102723181", "Trung tâm Tin học và Công nghệ số", "", ""],
    ["0106858609", "Công ty Cổ phần VETC", "https://tracuuhoadon.vetc.com.vn/", ""],
    ["0315151651", "Công ty TNHH Phần mềm PVS", "", ""],
    ["0310151739", "Công ty Cổ phần Dịch vụ Thương mại Việt Nam trực tuyến", "", ""],
    ["0312575123", "Công ty TNHH Ecount Việt Nam", "", ""],
    ["0107732197", "Công ty Cổ phần ATIS", "", ""],
    ["0101659906", "Công ty Cổ phần GMO-Z.com RUNSYSTEM", "", ""],
    ["0103019524", "Công ty Cổ phần Tin học - Viễn thông Hàng không", "", ""],
    ["0316114998", "Công ty TNHH Bizzi VietNam", "", ""],
    ["0316636497", "Công ty Cổ phần Công nghệ BEE", "", ""],
    ["0106249501", "Công ty Cổ phần MONT-E", "", ""],
    ["0201802839", "Công ty TNHH Tư vấn và Dịch vụ Home Casta", "", ""],
    ["4601328480", "Công ty CP Tư vấn và Chuyển giao công nghệ Sơn Phát", "", ""],
    ["0104359717", "Công ty Cổ phần công nghệ KIOTVIET", "", ""],
    ["0312662961", "Công ty Cổ phần công nghệ HARAVAN", "", ""],
    ["0104789847", "Công ty Cổ phần IPOS.VN", "https://tracuuhoadon.ipos.vn", ""],
    ["0110333410", "Công ty Cổ phần Dịch vụ Chữ ký số INTRUST", "", ""],
    ["0317509886", "Công ty Cổ phần SCHOOL TECH", "", ""],
    ["0103243195", "Công ty Cổ phần Công nghệ Sapo", "", ""],
    ["0109039397", "Công ty TNHH Pancake Việt Nam", "", ""],
    ["0109045760", "Công ty Cổ phần Technology Convergence Corporation", "", ""],
    ["0111090707", "Công ty Cổ phần Giải pháp số IGAS", "", ""],
    ["0109996406", "Công ty TNHH OG Technologies", "", ""],
    ["0318511655", "Công ty Cổ phần giải pháp doanh nghiệp TTC", "", ""],
    ["0109193102", "Công ty Cổ phần phần mềm IAM Việt Nam", "", ""],
    ["0109959309", "Công ty Cổ phần Công nghệ thông minh SFIN", "", ""],
    ["0301463315", "Công ty TNHH Truyền hình cáp SaigonTourist", "", ""],
    ["0305289153", "Công ty Cổ phần Dịch vụ Di động Trực tuyến", "", ""],
    ["0111245245", "Công ty Cổ phần Công nghệ Go Việt Nam", "http://tracuu.gohoadon.vn", ""],
    ["0110784036", "Công ty TNHH Công nghệ và Dịch vụ thuế TAXNET", "", ""],
    ["0110585520", "Công ty Cổ phần Công nghệ AIBAT", "", ""],
    ["0108824877", "Công ty Cổ phần Nhanh.VN", "", ""],
    ["0106166781", "Công ty Cổ phần Công nghệ NCCA", "", ""],
    ["0108190282", "Công ty Cổ phần Ứng dụng Công nghệ Vũ Hải", "", ""],
    ["0311174986", "Công ty Cổ phần Công nghệ Trường Minh Thịnh", "https://tracuuhoadon.wiinvoice.vn", ""],
    ["0316794479", "Công ty TNHH Casso", "https://xinvoice.vn/tra-cuu-hoa-don/", ""],
    ["0108269133", "Công ty Cổ phần Dịch vụ EPAY", "", ""],
    ["0316887099", "Công ty Cổ phần Giải pháp ATOM", "https://tracuuhoadon.1invoice.vn/tra-cuu-hoa-don", ""],
    ["1602159776", "Công ty TNHH Dịch vụ và Giải pháp Phần mềm Bado", "", ""],
    ["0102595740", "Tổng Công ty Bưu điện Việt Nam", "", ""],
    ["0110400071", "Công ty CP Giải pháp số ONTIK", "", ""],
    ["0313994173", "Công ty CP Công nghệ và dịch vụ MOBILE-ID", "https://trustedbilling.mobile-id.vn/invoice-inquiry/?language=vi", ""],
    ["0111488368", "Công ty Cổ phần Sun-Invoice Việt Nam", "", ""],
    ["0108933234", "Công ty Cổ phần ESBT", "", ""],
    ["0307633556", "Công ty TNHH Tư vấn – Thương mại Khánh Linh", "https://winvoice.vn/tra-cuu", ""],
    ["0111423385", "Công ty TNHH LIMI Tech", "", ""],
    ["0109440464", "Công ty Cổ phần Chuyển đổi số TOPVN", "", ""],
    ["0111083957", "Công ty TNHH Công nghệ mới ATC", "", ""],
    ["0111566224", "Công ty CP JDX Group", "", ""],
    ["0317587186", "Công ty TNHH Cửa hàng thông minh", "", ""],
    ["0306731335", "Hóa đơn điện tử Thế Giới Di Động / Điện Máy Xanh", "https://hddt.thegioididong.com", ""],
]


class KhongKhop(Exception):
    """PDF tải về không khớp hóa đơn (trang tra cứu vẫn hoạt động)."""


class CanCaptcha(Exception):
    """Trang tra cứu đòi captcha: để người dùng làm ở bước có captcha."""


class LoiTai(Exception):
    """Lỗi khi tải PDF gốc (thông báo tiếng Việt, hiện cho người dùng)."""


# ───────────── File cấu hình nhà cung cấp ─────────────
def default_config():
    ds = []
    for mst, ten, url, khac in NCC_139:
        ds.append({"mst": mst, "mst_khac": [x.strip() for x in khac.split(",") if x.strip()], "ten": ten,
                   "ten_ngan": TEN_NGAN.get(CACH_TAI.get(mst, ""), ""), "cach_tai": CACH_TAI.get(mst, ""), "tra_cuu": url})
    return {"phien_ban": CFG_VER,
            "huong_dan": "Danh sách nhà cung cấp hóa đơn điện tử. mst = MST tổ chức cung cấp giải pháp (thẻ MSTTCGP trong XML). "
                         "cach_tai: misa, bkav, minvoice, ipos, vninvoice, hilo (tự động); vnpt, easyinvoice, viettel, ht, fast, tgdd (cần captcha); để trống = chưa hỗ trợ. "
                         "Có thể thêm nhà cung cấp mới vào cuối danh sách. Xóa file này để tool tạo lại bản mặc định.",
            "nha_cung_cap": ds}


def load_config(path, log=print):
    """Đọc nha_cung_cap.json; chưa có thì tạo. File cũ hơn bản tool: cập nhật danh sách mặc định, giữ nhà cung cấp người dùng tự thêm."""
    path = Path(path); d = default_config()
    try:
        u = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    except Exception as e:
        log(f"File {path.name} bị lỗi ({e}), dùng danh sách mặc định"); u = None
    if u and int(u.get("phien_ban", 0)) >= CFG_VER:
        cfg = u
    else:
        cfg = d
        if u:
            known = {x["mst"] for x in d["nha_cung_cap"]}
            extra = [x for x in u.get("nha_cung_cap", []) if x.get("mst") and x["mst"] not in known]
            cfg["nha_cung_cap"] += extra
            if u.get("nguoi_ban"): cfg["nguoi_ban"] = u["nguoi_ban"]       # giữ link tra cứu người dùng đã nhập
        try:
            path.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8"); log(f"Đã tạo/cập nhật {path}")
        except Exception as e: log(f"Không ghi được {path}: {e}")
    idx = {"_nguoi_ban": {re.sub(r"\D", "", k): v for k, v in (cfg.get("nguoi_ban") or {}).items() if isinstance(v, dict)}}
    for x in cfg.get("nha_cung_cap", []):
        for m in [x.get("mst", "")] + list(x.get("mst_khac") or []):
            m = re.sub(r"\D", "", str(m))[:10]
            if m: idx[m] = x
    return idx


HOST_NCC = [("vnpt-invoice.com.vn", "vnpt"), ("meinvoice.vn", "misa"), ("ehoadon.vn", "bkav"), ("minvoice.com.vn", "minvoice"),
            ("ipos.vn", "ipos"), ("easyinvoice.com.vn", "easyinvoice"), ("viettel.vn", "viettel"), ("htinvoice.vn", "ht")]


def ncc_from_url(url):
    """Link tra cứu người dùng dán vào -> (cách tải, địa chỉ gốc). Không nhận ra -> ("", "")."""
    u = (url or "").strip()
    if not u: return "", ""
    if not re.match(r"^https?://", u, re.I): u = "https://" + u
    h = (urlparse(u).hostname or "").lower()
    for suf, k in HOST_NCC:
        if h == suf or h.endswith("." + suf): return k, f"{urlparse(u).scheme.lower()}://{h}"
    return "", ""


def save_seller_link(path, mst, url, log=print):
    """Ghi nhớ link tra cứu của một người bán vào nha_cung_cap.json (mục nguoi_ban). url rỗng = xóa."""
    path = Path(path); mst = re.sub(r"[^0-9-]", "", mst or "")
    if not mst: raise ValueError("Thiếu mã số thuế người bán")
    load_config(path, log)                      # bảo đảm file đã có và đúng phiên bản
    cfg = json.loads(path.read_text(encoding="utf-8"))
    nb = cfg.setdefault("nguoi_ban", {})
    if not (url or "").strip():
        nb.pop(mst, None); k = base = ""
    else:
        k, base = ncc_from_url(url)
        if not k: raise ValueError("Chưa nhận ra nhà cung cấp từ link này. Tool hiện nhận link của: VNPT, MISA, BKAV, M-invoice, iPOS, EasyInvoice, Viettel, HT.")
        nb[mst] = {"cach_tai": k, "tra_cuu": base, "ngay": datetime.now().strftime("%d/%m/%Y")}
    cfg["huong_dan_nguoi_ban"] = "nguoi_ban: link tra cứu theo MST người bán (người dùng nhập trong tool), dùng khi XML không ghi nhà cung cấp hoặc trang tra cứu không theo mẫu chung."
    tmp = path.with_suffix(".tmp"); tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8"); os.replace(tmp, path)
    return k, base


def learn_seller(path, mst, cach_tai, log=print):
    """Ghi nhớ nhà cung cấp của người bán theo dữ liệu trang thuế (không có link). Không ghi đè link người dùng đã nhập."""
    path = Path(path); mst = re.sub(r"[^0-9-]", "", mst or "")
    if not mst or cach_tai not in TEN_NGAN: return False
    load_config(path, log)
    cfg = json.loads(path.read_text(encoding="utf-8"))
    nb = cfg.setdefault("nguoi_ban", {})
    if any(re.sub(r"\D", "", k) == re.sub(r"\D", "", mst) for k in nb): return False
    nb[mst] = {"cach_tai": cach_tai, "tra_cuu": "", "nguon": "trang thuế", "ngay": datetime.now().strftime("%d/%m/%Y")}
    tmp = path.with_suffix(".tmp"); tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8"); os.replace(tmp, path)
    return True


# ───────────── Đọc thông tin tra cứu trong XML ─────────────
def _norm(s):
    s = unicodedata.normalize("NFC", str(s or "")).lower()
    return re.sub(r"[\s_\-.:]", "", s)


def read_info(raw, ncc_idx):
    """XML hóa đơn -> thông tin cần để tải PDF gốc."""
    root = ET.fromstring(raw)
    def t(el, tag):
        x = el.find(".//" + tag) if el is not None else None
        return (x.text or "").strip() if x is not None and x.text else ""
    tc, nb, nm = root.find(".//TTChung"), root.find(".//NBan"), root.find(".//NMua")
    kv = {}
    for x in root.iter("TTin"):
        k = (x.findtext("TTruong") or "").strip(); v = (x.findtext("DLieu") or "").strip()
        if k and v and _norm(k) not in kv: kv[_norm(k)] = v
    dl = root.find(".//DLHDon"); did = (dl.get("Id") or "").strip() if dl is not None else ""
    tcgp = t(tc, "MSTTCGP") or t(root, "MSTTCGP")
    info = {"mau": t(tc, "KHMSHDon"), "kh": t(tc, "KHHDon"), "so": t(tc, "SHDon"), "ngay": t(tc, "NLap")[:10],
            "mstb": t(nb, "MST"), "tenb": t(nb, "Ten"), "mstm": t(nm, "MST"), "tenm": t(nm, "Ten"), "tong": t(root, "TgTTTBSo"),
            "tcgp": tcgp, "ncc": "", "ncc_ten": "", "code": "", "id": did, "portal": "", "doan": False}
    x = ncc_idx.get(re.sub(r"\D", "", tcgp)[:10]) if tcgp else None
    if x:
        info["ncc"] = x.get("cach_tai") or ""; info["ncc_ten"] = x.get("ten_ngan") or x.get("ten") or tcgp
        k0 = CACH_TAI.get(re.sub(r"\D", "", tcgp)[:10], "")
        if not info["ncc"] and k0: info["ncc"], info["ncc_ten"] = k0, TEN_NGAN[k0]      # file cấu hình cũ chưa có nhà này
    elif CACH_TAI.get(re.sub(r"\D", "", tcgp)[:10]):
        info["ncc"] = CACH_TAI[re.sub(r"\D", "", tcgp)[:10]]; info["ncc_ten"] = TEN_NGAN[info["ncc"]]
    else:      # XML không ghi MSTTCGP: đoán theo các trường riêng của từng nhà cung cấp
        portal = kv.get("portallink", "")
        if "transactionid" in kv: info["ncc"] = "misa"
        elif "easyinvoice" in portal.lower(): info["ncc"] = "easyinvoice"
        elif "mãsốbímật" in kv: info["ncc"] = "viettel"
        elif "mtcuu" in kv and "htinvoice" in kv.get("ddtc", "").lower(): info["ncc"] = "ht"
        elif "fkey" in kv and not portal and ("extra01" in kv or "cuscode" in kv): info["ncc"] = "ipos"
        if info["ncc"]:
            info["doan"] = True; info["ncc_ten"] = TEN_NGAN[info["ncc"]]
        else:
            info["ncc_ten"] = ("MST " + tcgp) if tcgp else "Không rõ nhà cung cấp"
    if not info["ncc"] and re.sub(r"\D", "", info["mstb"]).startswith("0311609355"):     # FPT Shop (Bán lẻ Kỹ thuật số FPT): trang riêng, XML máy tính tiền không có mã tra cứu
        info["ncc"], info["ncc_ten"], info["doan"] = "fptshop", "FPT Shop", False
        info["ly_do"] = ("cần Mã nhận hóa đơn in trên PDF hoặc số điện thoại lúc mua, XML trang thuế không có. "
                         "Tải tay tại hddt.fptshop.com.vn, đặt cùng tên với file XML")
    if not info["ncc"] and re.sub(r"\D", "", tcgp).startswith("0100686209"):       # MobiFone Invoice: tra bằng Mã nhận hóa đơn chỉ in trên PDF
        info["ncc_ten"] = "MobiFone Invoice"
        info["ly_do"] = ("cần Mã nhận hóa đơn in trên PDF, XML trang thuế không có. "
                         "Tải tay tại tracuuhoadon.mobifoneinvoice.vn, đặt cùng tên với file XML")
    if is_petrolimex(info.get("tenb")) and (not info["ncc"] or (info["ncc"] == "vnpt" and (info["kh"] or "").upper().startswith("K"))):      # Petrolimex (kể cả XML ghi VNPT) tra ở trang riêng hoadon.petrolimex.com.vn
        info["_plx_vnpt"] = info["ncc"] == "vnpt"         # XML ghi VNPT: thử trang VNPT của người bán trước (vd. Vận tải Petrolimex Nghệ Tĩnh)
        info["ncc"], info["ncc_ten"], info["doan"] = "petrolimex", TEN_NGAN["petrolimex"], False
    sb = (ncc_idx.get("_nguoi_ban") or {}).get(re.sub(r"\D", "", info["mstb"]))
    if sb and sb.get("nguon") in ("trang thuế", "đoán") and info["ncc"] and info["ncc"] != sb.get("cach_tai"):
        sb = None        # nhà cung cấp chỉ đoán (theo T-VAN/tên): XML ghi rõ nhà cung cấp khác thì tin XML
    if sb and sb.get("cach_tai") in TEN_NGAN:       # người dùng đã nhập link tra cứu cho người bán này: ưu tiên
        info["ncc"] = sb["cach_tai"]; info["ncc_ten"] = TEN_NGAN[sb["cach_tai"]]; info["doan"] = sb.get("nguon") == "đoán"; info["link"] = sb.get("tra_cuu", "")
        if info["doan"]: info["_doan_link"] = info["link"]
    n = info["ncc"]
    if n == "misa":
        info["code"] = kv.get("transactionid") or (did if re.fullmatch(r"[A-Za-z0-9_]{8,20}", did or "") else "")
    elif n == "bkav":
        info["code"] = did if re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", did or "") else ""
    elif n == "minvoice":
        info["code"] = kv.get("mãtracứu") or kv.get("matracuu") or kv.get("sốbảomật") or kv.get("sobaomat") or ""     # bản M-invoice mới ghi "Số bảo mật"
    elif n in ("ipos", "easyinvoice"):
        info["code"] = kv.get("fkey", ""); info["portal"] = kv.get("portallink", "")
        if n == "easyinvoice" and not info["portal"] and info.get("link"): info["portal"] = info["link"]
    elif n == "viettel":
        info["code"] = kv.get("mãsốbímật", "")
    elif n == "ht":
        info["code"] = kv.get("mtcuu", ""); info["portal"] = kv.get("ddtc", "") or info.get("link", "")
    elif n == "vninvoice":
        info["code"] = kv.get("mãbảomật") or kv.get("mabaomat") or kv.get("mãtracứu") or kv.get("matracuu") or ""
        info["vn_id"] = re.sub(r"\D", "", did or "")
        if info["code"] and not info["vn_id"]: info["code"] = ""
    elif n == "hilo":
        info["code"] = kv.get("fkey", "")
    elif n == "fast":
        info["code"] = kv.get("keysearch", "")
    elif n == "tgdd":
        info["code"] = re.sub(r"\D", "", t(nm, "SDThoai"))          # trang Thế Giới Di Động tra theo số điện thoại người mua + số hóa đơn
    if n in AUTO: info["loai"] = "auto" if info["code"] else "none"
    elif n in CAPTCHA: info["loai"] = "captcha" if (n in ("vnpt", "petrolimex") or info["code"]) else "none"     # VNPT tra theo số hóa đơn; nhà khác cần mã tra cứu
    else: info["loai"] = "none"
    if n in AUTO | CAPTCHA and n not in ("vnpt", "petrolimex") and not info["code"]:
        info["ly_do"] = "XML không có mã tra cứu (hay gặp ở hóa đơn máy tính tiền), trang tra cứu " + TEN_NGAN.get(n, n) + " chỉ tìm theo mã này"
        if n == "tgdd": info["ly_do"] = "XML không có số điện thoại người mua, trang Thế Giới Di Động chỉ tra theo số điện thoại + số hóa đơn"
    return info


# ───────────── Kiểm tra file PDF tải về ─────────────
def unpack(data):
    """Một số trang trả file zip chứa PDF: lấy PDF bên trong."""
    if data[:2] == b"PK":
        try:
            z = zipfile.ZipFile(io.BytesIO(data))
            n = next((n for n in z.namelist() if n.lower().endswith(".pdf")), None)
            if n: return z.read(n)
        except Exception: pass
    return data


def check_pdf(data, info):
    """-> (kết quả, lý do). kết quả: 'ok' khớp số HĐ + MST người bán; 'chua_doi_chieu' không đọc được chữ trong PDF; 'sai' không khớp / không phải PDF."""
    if not data or data[:5] != b"%PDF-":
        head = re.sub(r"<[^>]+>|\s+", " ", (data or b"")[:300].decode("utf-8", "replace")).strip()[:120]
        return "sai", "trang tra cứu không trả về file PDF" + (" (" + head + ")" if head else "")
    if len(data) < 5000: return "sai", f"file PDF quá nhỏ ({len(data)} byte)"
    try:
        from pypdf import PdfReader
        rd = PdfReader(io.BytesIO(data))
        text = "\n".join((p.extract_text() or "") for p in rd.pages[:3])
    except ImportError:
        return "chua_doi_chieu", "tool thiếu thư viện pypdf nên chưa đối chiếu nội dung"
    except Exception as e:
        return "chua_doi_chieu", f"không đọc được chữ trong PDF ({type(e).__name__})"
    digits = re.sub(r"\D", "", text)
    if len(digits) < 8: return "chua_doi_chieu", "PDF không có chữ đọc được (có thể là ảnh)"
    so = (info.get("so") or "").lstrip("0") or "0"
    mst = re.sub(r"\D", "", info.get("mstb") or "")
    ok_so = re.search(r"(?<!\d)0*" + re.escape(so) + r"(?!\d)", text) is not None
    ok_mst = (not mst) or mst in digits
    if ok_so and ok_mst: return "ok", ""
    miss = [x for x, ok in (("số hóa đơn " + so, ok_so), ("MST người bán " + mst, ok_mst)) if not ok]
    return "sai", "PDF tải về không thấy " + " và ".join(miss)


def save_atomic(path, data):
    """Ghi file mới ra .tmp rồi thay thế, để không bao giờ còn lại file PDF dở dang."""
    path = Path(path); tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    try: os.replace(tmp, path)
    except PermissionError:
        try: tmp.unlink()
        except Exception: pass
        raise LoiTai("file PDF đang mở trong chương trình khác, hãy đóng file rồi tải lại")


# ───────────── Các bộ tải (chạy trong luồng trình duyệt) ─────────────
B64_FETCH = """async ({url, method, headers, body}) => {
  const r = await fetch(url, {method: method || 'GET', headers: headers || {}, body, credentials: 'include'});
  const b = new Uint8Array(await r.arrayBuffer()); let s = '';
  for (let i = 0; i < b.length; i += 32768) s += String.fromCharCode.apply(null, b.subarray(i, i + 32768));
  return {status: r.status, ctype: r.headers.get('content-type') || '', b64: btoa(s), url: r.url};
}"""
ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,application/pdf,*/*;q=0.8"


def _fetch(pg, url, **kw):
    r = pg.evaluate(B64_FETCH, {"url": url, **kw})
    return r["status"], base64.b64decode(r["b64"] or ""), r.get("ctype", "")


def _open(pg, url, host, wait="domcontentloaded"):
    if not urlparse(pg.url).netloc.endswith(host):      # host: phần đuôi tên miền (trang có thể tự chuyển www. <-> không www.)
        pg.goto(url, wait_until=wait, timeout=60000)
    for _ in range(40):           # trang chống bot (Cloudflare) tự chuyển sau vài giây
        try:
            if "just a moment" not in (pg.title() or "").lower(): break
        except Exception: pass
        pg.wait_for_timeout(500)


def get_misa(pg, info):
    _open(pg, "https://www.meinvoice.vn/tra-cuu/", "meinvoice.vn")
    st, data, ct = _fetch(pg, "/tra-cuu/DownloadHandler.ashx?Type=pdf&Code=" + quote(info["code"], safe=""), headers={"Accept": ACCEPT})     # cùng tên miền với trang đang mở
    if st != 200: raise LoiTai(f"MISA trả lỗi {st}")
    if not data: raise LoiTai("MISA không trả file (mã tra cứu không đúng hoặc hóa đơn không còn trên MISA)")
    return data


BKAV_PB_JS = """async () => {
  const f = document.forms[0]; if (!f) return {err: 'no form'};
  const fd = new FormData(f); fd.set('__EVENTTARGET', 'lbtDownloadAsPdf'); fd.set('__EVENTARGUMENT', '');
  const r = await fetch(f.action, {method: 'POST', body: new URLSearchParams(fd), credentials: 'include',
                                   headers: {'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8'}});
  const b = new Uint8Array(await r.arrayBuffer()); let s = '';
  for (let i = 0; i < b.length; i += 0x8000) s += String.fromCharCode.apply(null, b.subarray(i, i + 0x8000));
  return {status: r.status, b64: btoa(s)};
}"""


def get_bkav(pg, info):
    pg.goto("https://van.ehoadon.vn/Lookup?InvoiceGUID=" + quote(info["code"]) + "&ViewATF=", wait_until="domcontentloaded", timeout=60000)
    html = pg.content()
    paths = re.findall(r"DownloadFile\(\s*'([^']+?\.pdf)'", html, re.I)
    if paths:            # mẫu trang cũ: đường dẫn file PDF có sẵn trong trang
        kh = (info.get("kh") or "").upper()
        p = next((x for x in paths if kh and kh in x.upper()), paths[0])
        if "Invoice_View/" in p: p = p.split("Invoice_View/", 1)[1]
        p = re.sub(r"^[./]+", "", p)
        st, data, ct = _fetch(pg, "https://van.ehoadon.vn/Invoice_View/" + p, headers={"Accept": ACCEPT})
        if st == 200 and data[:5] == b"%PDF-": return data
    if "lbtDownloadAsPdf" in html:     # mẫu trang mới (hóa đơn xem dạng HTML): nút «Download file Hóa đơn dạng PDF» = postback lbtDownloadAsPdf
        r = pg.evaluate(BKAV_PB_JS)
        data = base64.b64decode(r.get("b64") or "")
        if r.get("status") == 200 and data[:5] == b"%PDF-": return data
        raise LoiTai(f"BKAV không trả file PDF (mã {r.get('status')})")
    if paths: raise LoiTai("BKAV không trả file PDF")
    if re.search(r"g-recaptcha|recaptcha/api", html, re.I): raise CanCaptcha("BKAV đòi captcha")
    raise LoiTai("BKAV không tìm thấy hóa đơn theo mã trong XML")


def get_minvoice(pg, info):
    pg.goto("https://tracuuhoadon.minvoice.com.vn/tra-cuu-hoa-don", wait_until="domcontentloaded", timeout=60000)
    pg.wait_for_selector("#taxCode", timeout=30000)
    pg.fill("#taxCode", info["mstb"]); pg.fill("#checkCode", info["code"])
    pg.wait_for_timeout(600)
    try:
        with pg.expect_response(lambda r: "SearchInvoiceCaptcha" in r.url, timeout=45000) as ri:
            pg.click("button[type=submit]:has-text('Tra cứu')")
        resp = ri.value
    except Exception:
        if pg.locator("iframe[src*='recaptcha/api2/bframe']").count() and pg.locator("iframe[src*='recaptcha/api2/bframe']").first.is_visible():
            raise CanCaptcha("M-invoice đòi chọn hình captcha")
        raise LoiTai("M-invoice không phản hồi khi tra cứu")
    data = resp.body()
    if resp.status != 200 or data[:5] != b"%PDF-":
        try: msg = json.loads(data.decode("utf-8")).get("message") or ""
        except Exception: msg = ""
        if "recaptcha" in msg.lower(): raise CanCaptcha("M-invoice đòi captcha")
        raise LoiTai("M-invoice: " + (msg or f"không trả file PDF (mã {resp.status})"))
    return data


IPOS_JS = """async ({id, fkey, pattern, serial, cho}) => {
  const j = (u, m, b) => fetch(u, {method: m, headers: {'Content-Type': 'application/json; charset=utf-8', 'X-Requested-With': 'XMLHttpRequest'}, body: JSON.stringify(b)}).then(r => r.json());
  const d = await j('/Invoice/DownloadPDF', 'PUT', {Pattern: pattern, Serial: serial, Fkey: fkey, TaxCode: 'false', invIDs: id});
  if (!d || d.Status !== true || !d.FileName) return {err: 'iPOS không cho tải file PDF: ' + ((d && d.FileName) || JSON.stringify(d)).slice(0, 150)};
  const het = Date.now() + cho * 1000; let s = null, m = null;
  while (Date.now() < het) {
    await new Promise(r => setTimeout(r, 1500));
    s = await j('/Invoice/isCreatedFile', 'POST', {fileName: d.FileName});
    if (s && s.Status !== 'RUNNING') break;
  }
  m = ((s && s.Messages) || '').match(/href=['"]([^'"]+)/);
  if (!m) return {err: (s && s.Status === 'FAILED') ? 'máy chủ iPOS báo lỗi khi tạo file PDF' : 'iPOS tạo file PDF quá lâu (quá ' + cho + ' giây)'};
  const r = await fetch(m[1]); const b = new Uint8Array(await r.arrayBuffer()); let x = '';
  for (let i = 0; i < b.length; i += 32768) x += String.fromCharCode.apply(null, b.subarray(i, i + 32768));
  return {status: r.status, b64: btoa(x)};
}"""

IPOS_XEM_JS = """async ({id, fkey, pattern, serial}) => {
  const r = await fetch('/Invoice/InvPreview/', {method: 'POST', headers: {'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8', 'X-Requested-With': 'XMLHttpRequest'},
                        body: new URLSearchParams({invid: id, fkey, pattern, serial})});
  const d = await r.json();
  return {ok: !!(d && d.success !== false && d.data), html: (d && d.data) || '', msg: (d && d.messages) || ''};
}"""


def ipos_args(html):
    """Tham số nút xem hóa đơn. Mẫu mới (từ 12/2026): ajxCall4Portal(invid, fkey, pattern, serial, ...); mẫu cũ: (invid, pattern, serial, ...)."""
    m = re.search(r"ajxCall4Portal\(([^)]*)\)", html)
    if not m: return None
    a = re.findall(r"'([^']*)'", m.group(1))
    kh = lambda x: re.fullmatch(r"[0-9]?[CK]\d{2}[A-Z0-9]{2,4}", (x or "").upper()) is not None
    if len(a) >= 3 and kh(a[2]) and not (len(a) >= 4 and kh(a[3])):        # mẫu cũ, có thêm tham số phía sau (vd. HILO: '32783949','1','K26TDA','')
        return {"id": a[0], "fkey": "", "pattern": a[1], "serial": a[2]}
    if len(a) >= 4: return {"id": a[0], "fkey": a[1], "pattern": a[2], "serial": a[3]}
    if len(a) == 3: return {"id": a[0], "fkey": "", "pattern": a[1], "serial": a[2]}
    return None


def html_sang_pdf(pg, html):
    """In HTML ra PDF A4 bằng chính Chrome đang mở (lệnh in của Chrome, chạy được cả khi cửa sổ hiện)."""
    p2 = pg.context.new_page()
    try:
        p2.set_content(html, wait_until="load", timeout=60000)
        p2.wait_for_timeout(500)
        try: p2.set_viewport_size({"width": 600, "height": 900})       # khung hẹp: bề rộng trang = bề rộng thật của mẫu hóa đơn
        except Exception: pass
        p2.wait_for_timeout(200)
        rong = p2.evaluate("() => document.documentElement.scrollWidth") or 794
        le = 0.3; vua = (8.27 - 2 * le) * 96               # bề ngang in được của khổ A4 (px)
        ti_le = max(0.5, min(1.0, vua / rong))             # mẫu hóa đơn rộng hơn A4 thì thu nhỏ cho vừa, không bị mất mép phải
        cdp = pg.context.new_cdp_session(p2)
        r = cdp.send("Page.printToPDF", {"printBackground": True, "paperWidth": 8.27, "paperHeight": 11.69, "scale": ti_le,
                                         "marginTop": le, "marginBottom": le, "marginLeft": le, "marginRight": le})
        return base64.b64decode(r["data"])
    finally:
        try: p2.close()
        except Exception: pass


def get_ipos(pg, info):
    pg.goto("https://tracuuhoadon.ipos.vn/", wait_until="domcontentloaded", timeout=60000)
    try: pg.wait_for_function("() => { const t = document.querySelector('input[name=TokenReCaptcha]'); return t && t.value && t.value.length > 20 }", timeout=20000)
    except Exception: pass
    pg.fill("#key", info["code"])
    with pg.expect_navigation(timeout=45000, wait_until="domcontentloaded"):
        pg.click("form:has(#key) button[type=submit]")
    html = pg.content()
    a = ipos_args(html)
    if not a:
        if re.search(r"captcha", html, re.I) and re.search(r"không hợp lệ|thất bại", html, re.I): raise CanCaptcha("iPOS đòi xác minh captcha")
        raise LoiTai("iPOS không tìm thấy hóa đơn theo mã trong XML")
    return _ipos_tai(pg, info, a)


def _ipos_tai(pg, info, a, ten="iPOS", cho=40):
    """Đã có tham số hóa đơn trên trang kiểu iPOS: bấm Tải PDF; kẹt thì in bản xem hóa đơn ra PDF."""
    if not a["fkey"]: a["fkey"] = info["code"]
    r = pg.evaluate(IPOS_JS, dict(a, cho=cho))
    if not r.get("err") and r.get("status") == 200 and base64.b64decode(r["b64"][:8] or "")[:4] in (b"%PDF", b"PK\x03\x04"): return base64.b64decode(r["b64"])
    loi = (r.get("err") or f"iPOS trả lỗi {r.get('status')}").replace("iPOS", ten)
    # Nút "Tải PDF" của iPOS hay bị kẹt ở bước tạo file: in bản xem hóa đơn (đúng mẫu của iPOS) ra PDF
    x = pg.evaluate(IPOS_XEM_JS, a)
    if not x.get("ok") or "<" not in x.get("html", ""): raise LoiTai(loi + "; xem hóa đơn cũng không được" + (f" ({x.get('msg')})" if x.get("msg") else ""))
    data = html_sang_pdf(pg, x["html"])
    info["_ipos_in"] = loi
    return data


# ── HILO (T-VAN HILO 0106713804): người bán có trang tra cứu riêng, cùng phần mềm với iPOS. Mã = Fkey trong XML.
#    Ahamove in trên hóa đơn «Tra cứu tại hoadon.ahamove.com». reCAPTCHA v3 ẩn (không phải gõ), như trang iPOS.
HILO_HOST = {"0313506115": "https://hoadon.ahamove.com"}
HILO_CHUNG = "https://tracuuhddt78.hilo.com.vn"
HILO_TIM_JS = """async ({key}) => {
  const f = [...document.forms].find(x => x.querySelector('[name=TokenReCaptcha]')) || document.querySelector('form:has([name=key])');
  if (!f) return {err: 'trang tra cứu HILO đã đổi giao diện'};
  let tok = (f.querySelector('[name=TokenReCaptcha]') || {}).value || '';
  try {
    const k = ([...document.scripts].map(x => x.src || '').join(' ').match(/render=([\\w-]{20,})/) || [])[1];
    if (window.grecaptcha && k) tok = await new Promise(ok => grecaptcha.ready(() => grecaptcha.execute(k, {action: 'SearchInvoiceByFkeyTaxCode'}).then(ok, () => ok(tok))));
  } catch (e) {}
  const fd = new URLSearchParams(new FormData(f));
  fd.set('TokenReCaptcha', tok); fd.set('key', key); if (!fd.get('Srid')) fd.set('Srid', '1');
  const r = await fetch(f.getAttribute('action') || '/Invoice/search', {method: 'POST', body: fd, credentials: 'include'});
  return {status: r.status, html: await r.text()};
}"""


def get_hilo(pg, info):
    mst = re.sub(r"\D", "", info.get("mstb") or "")[:10]
    hosts = [h for h in [(info.get("link") or "").rstrip("/"), HILO_HOST.get(mst, ""), HILO_CHUNG] if h]
    loi = ""
    for host in dict.fromkeys(hosts):
        try:
            _goto(pg, host + "/", timeout=45000)
            pg.wait_for_selector("[name=TokenReCaptcha], [name=key]", state="attached", timeout=20000)
        except Exception: loi = f"không mở được {host.split('//')[1]}"; continue
        try: pg.wait_for_function("() => { const t = document.querySelector('[name=TokenReCaptcha]'); return !t || (t.value && t.value.length > 20) }", timeout=15000)
        except Exception: pass
        r = pg.evaluate(HILO_TIM_JS, {"key": info["code"]})
        if r.get("err"): loi = r["err"]; continue
        a = ipos_args(r.get("html") or "")
        if not a:
            loi = f"{host.split('//')[1]} không tìm thấy hóa đơn theo mã Fkey trong XML"; continue
        return _ipos_tai(pg, info, a, ten="HILO", cho=25)
    raise LoiTai("HILO: " + (loi or "không tra được") + ("" if mst in HILO_HOST else ". Người bán này có thể dùng trang tra cứu riêng (xem chân hóa đơn)"))


# ── VN-Invoice (VNIS 0101352495, vd. Điện lực MIPEC): cổng tracuu.v50.vninvoice.vn. Tải PDF không cần captcha:
#    gửi mẫu số, ký hiệu, số HĐ (8 chữ số), Id trong XML (DLHDon Id="Id-<số>"), MST người bán và «Mã bảo mật» trong XML.
VNI_URL = "https://tracuu.v50.vninvoice.vn"
VNI_API = "https://gateway.v50.vninvoice.vn/api/portal/PortalApiService/download/public/unofficial"
VNI_JS = """async ({url, body}) => {
  const r = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json', 'Accept': 'application/json, text/plain, */*'}, body: JSON.stringify(body)});
  const t = await r.text(); let j = null; try { j = JSON.parse(t); } catch (e) {}
  return {status: r.status, j, t: j ? '' : t.slice(0, 200)};
}"""


def get_vninvoice(pg, info):
    _open(pg, VNI_URL + "/", "vninvoice.vn")
    try: mau = int(re.sub(r"\D", "", info.get("mau") or "1") or 1)
    except ValueError: mau = 1
    body = {"templateNo": mau, "serialNo": (info["kh"] or "").upper(), "invoiceNo": (info["so"] or "").lstrip("0").zfill(8),
            "id": int(info["vn_id"]), "vnisType": 1, "sellerTaxCode": info["mstb"], "transactionId": info["code"]}
    r = pg.evaluate(VNI_JS, {"url": VNI_API, "body": body})
    j = r.get("j") or {}
    if r.get("status") == 200 and j.get("fileBytes"):
        return base64.b64decode(j["fileBytes"])
    msg = ""
    if isinstance(j, dict):
        e = j.get("error")
        msg = (e.get("message") if isinstance(e, dict) else e) or j.get("message") or ""
    raise LoiTai("VN-Invoice: " + (msg or r.get("t") or f"không trả file PDF (mã {r.get('status')})"))


GETTERS = {"misa": get_misa, "bkav": get_bkav, "minvoice": get_minvoice, "ipos": get_ipos, "vninvoice": get_vninvoice, "hilo": get_hilo}


# ───────────── Nhà cung cấp cần captcha: tool điền sẵn, chụp ảnh mã, người dùng gõ ─────────────
# Mỗi nhà có 3 hàm chạy trong luồng trình duyệt: mở (trả ảnh PNG của mã), gửi mã (trả ("ok", pdf) hoặc ("sai", ảnh mới)), đổi mã (trả ảnh mới).
def _goto(pg, url, timeout=45000):
    """Mở trang; nếu lần mở trước vừa lỗi (trang lỗi của Chrome chen vào) thì thử lại một lần."""
    for i in range(2):
        try: return pg.goto(url, wait_until="domcontentloaded", timeout=timeout)
        except Exception as e:
            if i or "interrupted by another navigation" not in str(e): raise
            pg.wait_for_timeout(500)


def _shot(pg, sel):
    try: pg.wait_for_function("s => { const i = document.querySelector(s); return i && i.complete && i.naturalWidth > 0 }", arg=sel, timeout=15000)
    except Exception: raise LoiTai("trang tra cứu không hiện ảnh mã captcha")
    return pg.locator(sel).first.screenshot()


def _new_img(pg, sel):
    pg.evaluate("s => { const i = document.querySelector(s); i.src = i.src.split('?')[0] + '?t=' + Date.now(); }", sel)
    pg.wait_for_timeout(300)
    return _shot(pg, sel)


VNPT_FILL_JS = """async ({mst, mau, kh, so, mua}) => {
  const $ = window.jQuery; if (!$ || !document.querySelector('#CodeTax')) return {err: 'trang tra cứu VNPT của người bán không mở được'};
  const wait = async (f, ms) => { for (let i = 0; i < ms / 250; i++) { if (f()) return true; await new Promise(r => setTimeout(r, 250)); } return f(); };
  $('#slTracuu').val('1').trigger('change');
  $('#CodeTax').val(mst).trigger('change').trigger('blur').trigger('keyup');
  const P = document.querySelector('#Pattern'), S = document.querySelector('#Serial');
  if (!await wait(() => P.options.length > 0, 15000)) return {err: 'trang VNPT không tải được mẫu số hóa đơn của người bán'};
  const all = [...P.options].map(o => o.value).filter(Boolean);
  const pats = all.filter(v => v.split('/')[0] === mau);
  const has = () => [...S.options].find(o => o.value.toUpperCase() === kh);
  for (const pt of (pats.length ? pats : all)) {
    $('#Pattern').val(pt).trigger('change');
    await new Promise(r => setTimeout(r, 300));
    await wait(() => !window.jQuery || jQuery.active === 0, 8000);   // đợi trang nạp lại danh sách ký hiệu xong (nạp lại sẽ chọn về ký hiệu đầu)
    await wait(has, 6000);
    await new Promise(r => setTimeout(r, 500));
    const o = has();
    if (o) {
      $('#Serial').val(o.value).trigger('change');
      await new Promise(r => setTimeout(r, 300));
      await wait(() => !window.jQuery || jQuery.active === 0, 5000);
      $('#Pattern').val(pt); $('#Serial').val(o.value);
      $('#InvNo').val(so); $('#nameCus').val(mua); $('#captch').val('');
      return {ok: true, pattern: pt, serial: o.value};
    }
  }
  return {err: 'trang VNPT của người bán không có ký hiệu ' + kh + ' (mẫu số có: ' + all.join(', ') + ')'};
}"""

VNPT_POST_JS = """async ({val, pattern, serial, so, mua}) => {
  const c = document.querySelector('#captch'); c.value = val;
  const set = (id, v) => { const e = document.getElementById(id); if (e && v) e.value = v; return e ? e.value : ''; };
  set('slTracuu', '1'); set('Pattern', pattern); set('Serial', serial); set('InvNo', so); set('nameCus', mua);
  if (serial && set('Serial', serial) !== serial) return {status: 0, html: '', err: 'không chọn được ký hiệu ' + serial + ' trên trang VNPT'};
  const f = c.form; const fd = new URLSearchParams(new FormData(f));
  const r = await fetch(f.action || location.href, {method: 'POST', body: fd, credentials: 'include'});
  return {status: r.status, html: await r.text()};
}"""
VNPT_IMG = "img.captcha_img"


# ── VNPT: trang tra cứu riêng của từng người bán. Thường là <MST>-tt78.vnpt-invoice.com.vn, nhưng nhiều người bán dùng
#    tên viết liền không dấu (vd. remtaiphat-tt78). Tool đoán từ tên người bán, chỉ giữ địa chỉ có thật (tra DNS),
#    và trang đúng phải có ký hiệu hóa đơn của người bán (VNPT_FILL_JS kiểm tra), nên đoán nhầm không tải nhầm.
_LOAI_DN = ["cong ty trach nhiem huu han", "trach nhiem huu han", "cong ty co phan", "tong cong ty", "cong ty", "cty", "ctcp", "tnhh", "co phan",
            "mot thanh vien", "hai thanh vien tro len", "hai thanh vien", "mtv", "chi nhanh", "ho kinh doanh", "hkd", "doanh nghiep tu nhan", "dntn",
            "hop tac xa", "htx", "tap doan"]
_NGANH = ["xuat nhap khau", "san xuat", "thuong mai", "dich vu", "xay dung", "dau tu", "phat trien", "ky thuat", "cong nghe", "kinh doanh",
          "quoc te", "giai phap", "tmdv", "xnk", "tm", "dv", "sx", "va", "&"]


def _khong_dau(s):
    s = unicodedata.normalize("NFD", str(s or "").replace("Đ", "D").replace("đ", "d"))
    return re.sub(r"[^a-z0-9 ]+", " ", "".join(c for c in s if unicodedata.category(c) != "Mn").lower())


def vnpt_slugs(ten):
    """Tên người bán -> các tên viết liền có thể dùng làm địa chỉ trang VNPT (đoán, nhiều khả năng nhất trước)."""
    t = " " + " ".join(_khong_dau(ten).split()) + " "
    for p in _LOAI_DN: t = t.replace(" " + p + " ", " ")
    full = t.split(); core = list(full)
    while core:
        for p in _NGANH:
            w = p.split()
            if core[:len(w)] == w and len(core) > len(w): core = core[len(w):]; break
        else: break
    out = []
    if "petrolimex" in full and full.index("petrolimex") + 1 < len(full):      # vd. «Vận tải và dịch vụ Petrolimex Nghệ Tĩnh» -> petrolimexnghetinh
        out.append("petrolimex" + "".join(full[full.index("petrolimex") + 1:]))
    for c in ("".join(core), "".join(full)):       # chỉ tên đầy đủ: ghép vài chữ cuối dễ trùng công ty khác (vd. "thanhan")
        if 4 <= len(c) <= 40 and c not in out: out.append(c)
    return out


_DNS = {}
def _co_that(host):
    if host not in _DNS:
        try: socket.getaddrinfo(host, 443); _DNS[host] = True
        except Exception: _DNS[host] = False
    return _DNS[host]


def vnpt_hosts(mst, ten="", link=""):
    """Danh sách trang VNPT nên thử cho người bán: link người dùng nhập, theo MST, rồi theo tên (chỉ giữ địa chỉ có thật)."""
    mst = re.sub(r"[^0-9-]", "", mst or "")
    cand = ([f"{mst}-tt78.vnpt-invoice.com.vn", f"{mst}.vnpt-invoice.com.vn"] if mst else []) + \
           [f"{c}{t}.vnpt-invoice.com.vn" for c in vnpt_slugs(ten) for t in ("-tt78", "")]
    with ThreadPoolExecutor(8) as ex: ok = list(ex.map(_co_that, cand))
    hosts = ["https://" + h for h, k in zip(cand, ok) if k]
    if not any(ok) and mst: hosts = ["https://" + h for h in cand[:2]]     # máy không tra được DNS: giữ cách cũ
    link = (link or "").rstrip("/")
    return ([link] if link else []) + [h for h in hosts if h != link]


def vnpt_guess(mst, ten):
    """Hóa đơn không rõ nhà cung cấp: có trang VNPT theo MST/tên người bán không? -> địa chỉ hoặc ''."""
    for h in vnpt_hosts(mst, ten):
        if _DNS.get(h.split("//")[1]): return h
    return ""


def vnpt_open(pg, info):
    mst = info["mstb"]; last = ""; errs = []
    link = info.get("link") if "vnpt-invoice.com.vn" in (info.get("link") or "") else ""
    for host in vnpt_hosts(mst, info.get("tenb", ""), link):
        try:
            _goto(pg, host + "/Portal/Index")
            pg.wait_for_selector("#CodeTax", state="attached", timeout=15000)
        except Exception as e:
            last = f"không mở được {host.split('//')[1]}"; continue
        so = (info["so"] or "").lstrip("0") or "0"
        r = pg.evaluate(VNPT_FILL_JS, {"mst": mst, "mau": info.get("mau") or "1", "kh": (info["kh"] or "").upper(), "so": so, "mua": info.get("mstm") or info.get("tenm") or ""})
        if r.get("err"): errs.append(f"{host.split('//')[1]}: {r['err']}"); continue
        info["_vnpt_host"] = host
        info["_vnpt_pattern"] = r["pattern"]; info["_vnpt_serial"] = r.get("serial") or ""
        info["_vnpt_so"] = so; info["_vnpt_mua"] = info.get("mstm") or info.get("tenm") or ""
        return _shot(pg, VNPT_IMG)
    if errs: raise LoiTai("VNPT: " + "; ".join(errs[:3]) + ". Nếu người bán dùng trang tra cứu khác, bấm «Nhập link tra cứu» và dán link in ở chân hóa đơn")
    raise LoiTai("VNPT: " + (last or "không mở được trang tra cứu của người bán") + ". Người bán có thể dùng trang tra cứu tên riêng: bấm «Nhập link tra cứu» và dán link in ở chân hóa đơn")


def _vnpt_row(htm, so):
    import html as H
    n = (so or "").lstrip("0") or "0"
    for tr in re.findall(r"<tr[\s\S]*?</tr>", htm, re.I):
        if "ajxCallv2(" not in tr: continue
        if not re.search(r"(?<![\d])0*" + re.escape(n) + r"(?![\d])", re.sub(r"<[^>]+>", " ", tr)): continue
        hv = re.search(r"<input[^>]*type=\"hidden\"[^>]*value=\"([^\"]+)\"", tr) or re.search(r"<input[^>]*value=\"([^\"]+)\"[^>]*type=\"hidden\"", tr)
        m = re.search(r"ajxCallv2\(\s*'([^']*)'\s*,\s*'([^']*)'\s*,\s*'([^']*)'", tr)
        if hv and m: return H.unescape(hv.group(1)), m.group(2), m.group(3)
    return None


def vnpt_submit(pg, info, val):
    r = pg.evaluate(VNPT_POST_JS, {"val": val, "pattern": info.get("_vnpt_pattern") or "", "serial": info.get("_vnpt_serial") or "",
                                   "so": info.get("_vnpt_so") or "", "mua": info.get("_vnpt_mua") or ""})
    if r.get("err"): raise LoiTai("VNPT: " + r["err"])
    htm = r.get("html") or ""
    if "không chính xác" in htm and "Mã xác thực" in htm and "ajxCallv2('" not in htm:
        return "sai", _new_img(pg, VNPT_IMG)
    row = _vnpt_row(htm, info["so"])
    _new_img(pg, VNPT_IMG)       # mã đã dùng một lần, lấy mã mới cho lần sau
    if not row:
        txt = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(r"<(script|style)[\s\S]*?</\1>", " ", htm)))
        m = re.search(r"(Không tìm thấy[^.<]{0,80}|không tồn tại[^.<]{0,80}|không đúng[^.<]{0,80})", txt, re.I)
        raise LoiTai("VNPT không tìm thấy hóa đơn" + (f" ({m.group(1).strip()})" if m else " (kiểm tra MST người mua trên hóa đơn)"))
    check, pattern, comid = row
    st, data, ct = _fetch(pg, f"/Share/DownloadPDF?pattern={pattern}&comid={comid}&idInvoice={quote(check, safe='')}", headers={"Accept": ACCEPT})
    if st != 200 or data[:5] != b"%PDF-": raise LoiTai(f"VNPT không trả file PDF (mã {st})")
    return "ok", data


def vnpt_refresh(pg, info):
    return _new_img(pg, VNPT_IMG)


EI_IMG = "img#captcha"
EI_DL_JS = """async ({tok}) => {
  let pc = ''; const n = (typeof pageCount !== 'undefined' ? pageCount : 1);
  for (let i = 1; i <= n; i++) { if (typeof showPageContent == 'function') showPageContent(i); pc += document.getElementById('container').innerHTML; if (i !== n) pc += "<p style='page-break-before: always'/>"; }
  const enc = typeof b64EncodeUnicode == 'function' ? b64EncodeUnicode(pc) : btoa(unescape(encodeURIComponent(pc)));
  const r = await fetch('/Invoice/DownloadPdfAndFileAttachFromAvailableHtml', {method: 'POST', headers: {'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8', 'X-Requested-With': 'XMLHttpRequest'}, body: new URLSearchParams({token: tok, html: enc})});
  let j; try { j = await r.json(); } catch (e) { return {err: 'EasyInvoice không tạo được file (mã ' + r.status + ')'}; }
  if (!j || !j.fileGuid) return {err: 'EasyInvoice không tạo được file: ' + JSON.stringify(j).slice(0, 150)};
  const d = await fetch('/Invoice/Download?fileGuid=' + encodeURIComponent(j.fileGuid) + '&fileName=' + encodeURIComponent(j.fileName || 'hoadon.zip'));
  const b = new Uint8Array(await d.arrayBuffer()); let s = '';
  for (let i = 0; i < b.length; i += 32768) s += String.fromCharCode.apply(null, b.subarray(i, i + 32768));
  return {status: d.status, b64: btoa(s)};
}"""


def _ei_base(info):
    p = (info.get("portal") or "").strip()
    if p and "easyinvoice" in p.lower():
        if not p.startswith("http"): p = "https://" + p
        u = urlparse(p); host = u.netloc
    else: host = f"{re.sub(r'[^0-9-]', '', info['mstb'])}hd.easyinvoice.com.vn"
    return info.get("_ei_base") or f"https://{host}"     # https trước: Chrome mới có thể chặn/treo khi mở trang http


def ei_open(pg, info):
    base = _ei_base(info); host = base.split("//")[1]
    for b in ([base] if info.get("_ei_base") else [f"https://{host}", f"http://{host}"]):
        try:
            _goto(pg, b + "/Search/Index", timeout=25000)
            pg.wait_for_selector("#iFkey", state="attached", timeout=15000)
            info["_ei_base"] = b; break
        except Exception: continue
    else: raise LoiTai("EasyInvoice: không mở được trang tra cứu " + host)
    pg.fill("#iFkey", info["code"])
    return _shot(pg, EI_IMG)


def ei_submit(pg, info, val):
    pg.fill("#Capcha", val)
    with pg.expect_navigation(timeout=45000, wait_until="domcontentloaded"):
        pg.click("#btnSubmit")
    msg = pg.evaluate("() => (document.querySelector('#msg') || {}).value || ''") or ""
    if re.search(r"capcha|captcha|mã xác", msg, re.I):
        try: pg.fill("#iFkey", info["code"])
        except Exception: pass
        return "sai", _shot(pg, EI_IMG)
    if msg: raise LoiTai("EasyInvoice: " + msg)
    try: pg.wait_for_selector("[name=downloadPdfAndFileAttach]", state="attached", timeout=20000)
    except Exception: raise LoiTai("EasyInvoice không hiện hóa đơn theo mã tra cứu trong XML")
    oc = pg.get_attribute("[name=downloadPdfAndFileAttach]", "onclick") or ""
    m = re.search(r"\('([^']+)'\)", oc)
    if not m: raise LoiTai("EasyInvoice: không đọc được nút tải PDF")
    r = pg.evaluate(EI_DL_JS, {"tok": m.group(1)})
    if r.get("err"): raise LoiTai(r["err"])
    if r.get("status") != 200: raise LoiTai(f"EasyInvoice trả lỗi {r.get('status')}")
    try: pg.goto(_ei_base(info) + "/Search/Index", wait_until="domcontentloaded", timeout=30000)   # về lại trang tra cứu cho hóa đơn sau
    except Exception: pass
    return "ok", base64.b64decode(r["b64"])


def ei_refresh(pg, info):
    return _new_img(pg, EI_IMG)


# ── Petrolimex (hóa đơn xăng dầu, ký hiệu K: trang thuế không có XML). hoadon.petrolimex.com.vn cho tra theo
#    MST người bán + ký hiệu + số + captcha ảnh. PDF do chính trang dựng (plxTaiPdf, giống nút «Tải file pdf»);
#    tải kèm XML gốc của người bán để đối chiếu đúng hóa đơn.
PLX_URL = "https://hoadon.petrolimex.com.vn"
PLX_IMG = "#SearchformByInfor img.captcha_img"
PLX_FILL_JS = """async ({mst, mau, kh, so}) => {
  const b = [...document.querySelectorAll('button.tab-link')].find(x => /thông tin/i.test(x.textContent)); if (b) b.click();
  await new Promise(r => setTimeout(r, 400));
  const f = document.querySelector('#SearchformByInfor'); if (!f) return {err: 'trang tra cứu Petrolimex đã đổi giao diện'};
  f.querySelector('#Comtaxcode').value = mst; f.querySelector('#Serial').value = kh; f.querySelector('#No').value = so;
  const P = f.querySelector('#Patern'); const o = [...P.options].find(x => x.value.split('/')[0] === mau) || P.options[0]; P.value = o.value;
  f.querySelector('#captch').value = '';
  return {ok: true, pattern: o.value};
}"""
PLX_POST_JS = r"""async ({val, so}) => {
  const f = document.querySelector('#SearchformByInfor'); f.querySelector('#captch').value = val;
  const r = await fetch(f.action, {method: 'POST', body: new URLSearchParams(new FormData(f)), credentials: 'include'});
  const h = await r.text();
  const n = String(so).replace(/^0+/, '') || '0';
  const m = [...h.matchAll(/ajxCall4PortalPDF\('([^']+)','([^']*)','([^']*)','([^']*)'\)/g)].find(x => (x[4].replace(/^0+/, '') || '0') === n);
  if (!m) return {none: true, status: r.status};
  const cc = m[1];
  const d = await $.ajax({type: 'POST', url: '/SearchInvoicebycode/ajxPreview/', data: 'checkCode=' + encodeURIComponent(cc)});
  if (!d || !d.str) return {err: 'trang Petrolimex không trả nội dung hóa đơn'};
  let html = d.str;
  if (!/class\s*=\s*["'][^"']*\binvoice-page\b/.test(html)) {   // mẫu cũ: trang thu nhỏ 0.8 và dồn sang trái -> căn giữa khổ A4
    const A4 = Math.round(210 / 25.4 * 96), t = document.createElement('div');
    t.style.cssText = 'position:absolute;left:-10000px;top:0;width:' + A4 + 'px'; t.innerHTML = html; document.body.appendChild(t);
    const W = Math.max(A4, t.scrollWidth); t.remove();
    const m = Math.max(0, (A4 - W * 0.8) / 2 / 0.8 - 10);
    html = '<div style="width:' + W + 'px;margin-left:' + m.toFixed(1) + 'px">' + html + '</div>';
  }
  const doc = await plxTaiPdf(html, 'hd.pdf', {scaleCu: 0.8, chiTaoPdf: true});
  const pdf = doc.output('datauristring').split(',')[1];
  let xml = '';
  try { const x = await fetch('/SearchInvoicebycode/DownloadXml/?checkCode=' + encodeURIComponent(cc), {credentials: 'include'}); if (x.ok) xml = await x.text(); } catch (e) {}
  return {pdf, xml};
}"""


def plx_open(pg, info):
    info.pop("_plx_via", None)
    if info.get("_plx_vnpt"):          # XML ghi VNPT: nhiều đơn vị Petrolimex (vd. vận tải) lập hóa đơn trên trang VNPT riêng
        try:
            img = vnpt_open(pg, info); info["_plx_via"] = "vnpt"; return img
        except LoiTai: pass
    _goto(pg, PLX_URL + "/")
    try: pg.wait_for_selector("#SearchformByInfor", state="attached", timeout=20000)
    except Exception: raise LoiTai("không mở được trang tra cứu Petrolimex")
    r = pg.evaluate(PLX_FILL_JS, {"mst": info["mstb"], "mau": (info.get("mau") or "1")[:1], "kh": (info["kh"] or "").upper(), "so": (info["so"] or "").lstrip("0") or "0"})
    if r.get("err"): raise LoiTai(r["err"])
    info["_plx_try"] = 0
    return _shot(pg, PLX_IMG)


def plx_submit(pg, info, val):
    if info.get("_plx_via") == "vnpt": return vnpt_submit(pg, info, val)
    r = pg.evaluate(PLX_POST_JS, {"val": val, "so": info["so"]})
    if r.get("err"): raise LoiTai("Petrolimex: " + r["err"])
    if r.get("none"):         # trang không báo riêng: gõ sai mã hoặc không có hóa đơn đều trả danh sách rỗng
        info["_plx_try"] = info.get("_plx_try", 0) + 1
        if info["_plx_try"] >= 3: raise LoiTai("Petrolimex không tìm thấy hóa đơn sau 3 lần (kiểm tra mã captcha, hoặc hóa đơn không phải của Petrolimex)")
        return "sai", _new_img(pg, PLX_IMG)
    xml = (r.get("xml") or "").encode("utf-8")
    if xml:                   # đối chiếu bằng XML gốc của người bán (PDF của trang là ảnh, không đọc được chữ)
        t = xml.decode("utf-8", "ignore")
        so_x = (re.search(r"<SHDon>\s*0*(\d+)\s*</SHDon>", t) or [None, ""])[1]
        mst_x = re.findall(r"<MST>([^<]+)</MST>", t)
        if so_x != ((info["so"] or "").lstrip("0") or "0") or (mst_x and re.sub(r"\D", "", mst_x[0]) != re.sub(r"\D", "", info["mstb"])):
            raise KhongKhop("Petrolimex trả hóa đơn không khớp số/MST người bán")
        info["_plx_xml"] = xml
    _new_img(pg, PLX_IMG)
    return "ok", base64.b64decode(r["pdf"])


def plx_refresh(pg, info):
    return _new_img(pg, VNPT_IMG if info.get("_plx_via") == "vnpt" else PLX_IMG)


# ── FAST e-Invoice (0100727825): einvoice.fast.com.vn, mã tra cứu = KeySearch trong XML + captcha ảnh.
#    File PDF chỉ cho lấy MỘT lần sau mỗi lần tra (lấy lần 2 ra rỗng), nên tool tự gọi, không để trang tự mở.
FAST_URL = "https://einvoice.fast.com.vn/index.aspx?c="
FAST_IMG = "#QueryExtender_Image"
FAST_JS = """async ({code, val}) => {
  const q = window.$find ? $find('QueryExtender') : null;
  const enc = s => (q && q.U$) ? q.U$(s) : btoa(unescape(encodeURIComponent(s)));
  const w = (q && q.W$) ? (q.W$() || '') : '';
  const u = './AppHandler/EInvoiceQuery.ashx';
  const r = await fetch(u + '?p=' + enc(code) + '&t=2&c=' + encodeURIComponent(val) + '&r=' + Date.now() + w, {method: 'POST', credentials: 'include'});
  const t = await r.text(); let a = null; try { a = JSON.parse(t); } catch (e) {}
  const o = Array.isArray(a) ? a[0] : a;
  if (!o) return {err: 'trang FAST trả dữ liệu lạ (mã ' + r.status + ')'};
  if (String(o.error) === '0') return {sai: true};
  if (String(o.error) !== '1' || !o.fileName) return {err: 'FAST không tìm thấy hóa đơn theo mã KeySearch trong XML' + (o.message ? ' (' + o.message + ')' : '')};
  const d = await fetch(u + '?p=' + enc(o.fileName) + '&t=4&c=' + encodeURIComponent(val) + '&n=' + encodeURIComponent(o.invoice || '') + '&r=' + Date.now() + w, {credentials: 'include'});
  const b = new Uint8Array(await d.arrayBuffer()); let x = '';
  for (let i = 0; i < b.length; i += 32768) x += String.fromCharCode.apply(null, b.subarray(i, i + 32768));
  return {status: d.status, b64: btoa(x)};
}"""


def fast_open(pg, info):
    try:
        _goto(pg, FAST_URL + quote(info["code"], safe=""))
        pg.wait_for_selector(FAST_IMG, state="attached", timeout=20000)
    except Exception: raise LoiTai("không mở được trang tra cứu FAST (einvoice.fast.com.vn)")
    return _shot(pg, FAST_IMG)


def fast_submit(pg, info, val):
    r = pg.evaluate(FAST_JS, {"code": info["code"], "val": val.strip()})
    if r.get("sai"): return "sai", fast_open(pg, info)
    if r.get("err"): raise LoiTai(r["err"])
    data = base64.b64decode(r.get("b64") or "")
    if r.get("status") != 200 or not data: raise LoiTai(f"FAST không trả file PDF (mã {r.get('status')})")
    return "ok", data


def fast_refresh(pg, info):
    return fast_open(pg, info)


# ── Thế Giới Di Động / Điện Máy Xanh (0306731335): hddt.thegioididong.com, tra theo SĐT người mua + số HĐ + captcha ảnh.
#    Lấy link «Xem hóa đơn» (PDF gốc); bỏ qua «Tải hóa đơn chuyển đổi» (bản chuyển đổi, chỉ cho tải một lần).
TGDD_URL = "https://hddt.thegioididong.com"
TGDD_IMG = "img[src*='getcaptchaimage' i]"
TGDD_JS = """async ({phone, so, val}) => {
  const r = await fetch('/Home/ListInvoice', {method: 'POST', credentials: 'include',
    headers: {'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8', 'X-Requested-With': 'XMLHttpRequest'},
    body: new URLSearchParams({phone, invoiceNum: so, captcha: val, isCallFromAuto: ''})});
  const t = await r.text(); let j = null; try { j = JSON.parse(t); } catch (e) {}
  if (j && j._error) return {msg: String(j._error)};
  const h = (j && typeof j === 'object') ? (j.html || j.data || j._html || JSON.stringify(j)) : t;
  const doc = new DOMParser().parseFromString(h, 'text/html');
  const rows = [...doc.querySelectorAll('tr')].filter(tr => tr.querySelector('a[href*="XemHoaDon" i]'));
  const n = String(so).replace(/^0+/, '') || '0';
  const row = rows.find(tr => (tr.textContent.match(/\\d+/g) || []).some(x => (x.replace(/^0+/, '') || '0') === n)) || (rows.length === 1 ? rows[0] : null);
  const a = row ? row.querySelector('a[href*="XemHoaDon" i]') : doc.querySelector('a[href*="XemHoaDon" i]');
  if (!a) return {none: true, txt: doc.body ? doc.body.textContent.replace(/\\s+/g, ' ').trim().slice(0, 150) : ''};
  const d = await fetch(a.getAttribute('href'), {credentials: 'include'});
  const b = new Uint8Array(await d.arrayBuffer()); let x = '';
  for (let i = 0; i < b.length; i += 32768) x += String.fromCharCode.apply(null, b.subarray(i, i + 32768));
  return {status: d.status, b64: btoa(x)};
}"""


def _tgdd_img(pg):
    pg.evaluate("s => { const i = document.querySelector(s); if (i) i.src = '/home/getcaptchaimage?prefix=' + Math.random().toString(36).slice(2); }", TGDD_IMG)
    pg.wait_for_timeout(300)
    return _shot(pg, TGDD_IMG)


def tgdd_open(pg, info):
    try:
        _goto(pg, TGDD_URL + "/")
        pg.wait_for_selector(TGDD_IMG, state="attached", timeout=20000)
    except Exception: raise LoiTai("không mở được trang tra cứu Thế Giới Di Động (hddt.thegioididong.com)")
    try:
        pg.fill("#phone", info["code"]); pg.fill("#billNum", (info["so"] or "").lstrip("0"))
    except Exception: pass
    return _shot(pg, TGDD_IMG)


def tgdd_submit(pg, info, val):
    r = pg.evaluate(TGDD_JS, {"phone": info["code"], "so": (info["so"] or "").lstrip("0") or "0", "val": val.strip()})
    if r.get("msg"):
        if re.search(r"mã xác nhận|captcha", r["msg"], re.I): return "sai", _tgdd_img(pg)
        raise LoiTai("Thế Giới Di Động: " + r["msg"])
    if r.get("none"): raise LoiTai("Thế Giới Di Động không tìm thấy hóa đơn theo SĐT người mua + số hóa đơn" + (f" ({r['txt']})" if r.get("txt") else ""))
    data = base64.b64decode(r.get("b64") or "")
    if r.get("status") != 200 or data[:5] != b"%PDF-": raise LoiTai(f"Thế Giới Di Động không trả file PDF (mã {r.get('status')})")
    try: _tgdd_img(pg)
    except Exception: pass
    return "ok", data


def tgdd_refresh(pg, info):
    return _tgdd_img(pg)


def is_petrolimex(ten):
    return "petrolimex" in _khong_dau(ten).replace(" ", "")


CAP_FLOWS = {"vnpt": (vnpt_open, vnpt_submit, vnpt_refresh), "easyinvoice": (ei_open, ei_submit, ei_refresh), "petrolimex": (plx_open, plx_submit, plx_refresh),
             "fast": (fast_open, fast_submit, fast_refresh), "tgdd": (tgdd_open, tgdd_submit, tgdd_refresh)}


# ───────────── Viettel (kéo thanh trượt), HT (tick reCAPTCHA): người dùng tự làm trong cửa sổ Chrome ─────────────
# Tool mở trang tra cứu, điền sẵn, đưa cửa sổ Chrome ra giữa màn hình; người dùng kéo/tick rồi bấm Tìm kiếm.
# Tool chỉ nghe kết quả trang trả về (không tự giải captcha) rồi lưu PDF.
MAN_TEXT = {"viettel": "Trong cửa sổ Chrome vừa hiện ra: kéo thanh trượt để ghép mảnh ảnh, rồi bấm Tìm kiếm.",
            "ht": "Trong cửa sổ Chrome vừa hiện ra: tick ô «Tôi không phải là người máy» (làm theo nếu Google hỏi thêm ảnh), rồi bấm Tra cứu."}


def show_window(pg, show=True):
    """Đưa cửa sổ Chrome tải PDF gốc ra màn hình (show=True) hoặc cất lại ra ngoài màn hình."""
    if not show and os.getenv("HDDT_GOC_SHOW", "0") == "1": return
    try:
        s = pg.context.new_cdp_session(pg)
        wid = s.send("Browser.getWindowForTarget")["windowId"]
        s.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"windowState": "normal"}})
        b = {"left": 80, "top": 40, "width": 1150, "height": 900} if show else {"left": -2400, "top": -2400}
        s.send("Browser.setWindowBounds", {"windowId": wid, "bounds": b})
        if show:                # đổi cỡ 1 điểm ảnh rồi trả lại: Chrome tính lại vị trí các khung (iframe) sau khi dời cửa sổ
            s.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"width": 1151}})
            s.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"width": 1150}})
        try: s.detach()
        except Exception: pass
    except Exception: pass
    if show:
        try: pg.bring_to_front()
        except Exception: pass


def _man_listen(pg, info, part):
    st = info["_man"] = {"resp": [], "err": "", "part": part}
    def on_resp(r):
        try:
            if part in r.url and r.request.method == "POST": st["resp"].append(r)
        except Exception: pass
    old = getattr(pg, "_hddt_man_cb", None)
    if old:
        try: pg.remove_listener("response", old)
        except Exception: pass
    pg.on("response", on_resp); pg._hddt_man_cb = on_resp


def man_close(pg, info=None):
    cb = getattr(pg, "_hddt_man_cb", None)
    if cb:
        try: pg.remove_listener("response", cb)
        except Exception: pass
        pg._hddt_man_cb = None
    show_window(pg, False)


VT_TAX = "input[formcontrolname=supplierTaxCode]"; VT_CODE = "input[formcontrolname=reservationCode]"


def viettel_open(pg, info):
    if not info.get("code"): raise LoiTai("XML không có «Mã số bí mật» của Viettel")
    show_window(pg, True)       # hiện cửa sổ TRƯỚC khi mở trang: khung xác minh (iframe) tạo lúc cửa sổ còn ngoài màn hình có thể không nhận cú bấm
    _goto(pg, "https://vinvoice.viettel.vn/utilities/invoice-search", timeout=60000)
    try: pg.wait_for_selector(VT_CODE, timeout=30000)
    except Exception: raise LoiTai("không mở được trang tra cứu Viettel")
    pg.fill(VT_TAX, info["mstb"]); pg.fill(VT_CODE, info["code"])
    _man_listen(pg, info, "/downloadPDF")
    show_window(pg, True)


def _ht_base(info):
    m = re.search(r"([a-z0-9.-]*htinvoice\.vn)", (info.get("portal") or "").lower())
    return "https://" + (m.group(1) if m else "laphoadon.htinvoice.vn")


def ht_open(pg, info):
    if not info.get("code"): raise LoiTai("XML không có mã tra cứu (MTCuu) của HT")
    show_window(pg, True)       # hiện cửa sổ trước: ô reCAPTCHA là iframe, tạo lúc cửa sổ ngoài màn hình thì không tick được
    _goto(pg, _ht_base(info) + "/TraCuu", timeout=60000)
    try: pg.wait_for_selector("#txtMaTraCuu", timeout=30000)
    except Exception: raise LoiTai("không mở được trang tra cứu HT")
    pg.fill("#txtMaTraCuu", info["code"])
    _man_listen(pg, info, "TimTheoMaTraCuu")
    show_window(pg, True)


def _json_msg(b):
    try:
        j = json.loads(b.decode("utf-8", "ignore"))
        if isinstance(j, dict):
            for k in ("data", "message", "Message", "title"):
                if isinstance(j.get(k), str) and j[k].strip(): return j[k].strip()[:200]
        if isinstance(j, str): return j[:200]
    except Exception: pass
    return re.sub(r"\s+", " ", b.decode("utf-8", "ignore"))[:150]


def man_poll(pg, info):
    """Gọi lặp lại trong lúc người dùng làm captcha. Trả ("ok", pdf) khi đã có PDF, ("wait", thông báo) khi chưa."""
    try: pg.wait_for_timeout(400)          # cho Playwright nhận các phản hồi mới của trang
    except Exception as e:
        if "closed" in str(e).lower(): raise LoiTai("cửa sổ Chrome tra cứu đã bị đóng")
        raise
    st = info.get("_man") or {}
    n = info["ncc"]
    while st.get("resp"):
        r = st["resp"].pop(0)
        try: body = r.body()
        except Exception: continue
        if n == "viettel":
            if r.status == 200 and body[:5] == b"%PDF-": return "ok", body
            if r.status == 200 and body[:2] == b"PK": return "ok", unpack(body)
            st["err"] = "Viettel báo: " + _json_msg(body) if body else f"Viettel trả lỗi {r.status}"
        elif n == "ht":
            tok = ""
            try:
                j = json.loads(body.decode("utf-8", "ignore"))
                tok = j if isinstance(j, str) else ""
            except Exception: pass
            if not tok:
                st["err"] = "HT không tìm thấy hóa đơn theo mã tra cứu trong XML" if r.status == 200 else f"HT trả lỗi {r.status}"
                continue
            s2, data, ct = _fetch(pg, _ht_base(info) + "/TraCuu/HienThiHoaDon?token=" + quote(tok, safe=""))
            htm = data.decode("utf-8", "ignore").replace("\\/", "/")
            m = re.search(r"(JVBER[A-Za-z0-9+/=\s]{200,})", htm)
            if not m: raise LoiTai(f"HT không trả nội dung PDF (mã {s2})")
            b = re.sub(r"\s+", "", m.group(1)).rstrip("="); b += "=" * (-len(b) % 4)
            return "ok", base64.b64decode(b)
    return "wait", st.get("err", "")


MAN_FLOWS = {"viettel": viettel_open, "ht": ht_open}


# ───────────── Gộp PDF hóa đơn thành một file để in ─────────────
def _so_int(v):
    try: return int(re.sub(r"\D", "", str(v or "")) or 0)
    except ValueError: return 0


def gop_sap_xep(items):
    """Thứ tự in: ngày hóa đơn (cũ -> mới), rồi tên người bán, rồi số hóa đơn."""
    return sorted(items, key=lambda x: (x.get("ngay") or "9999-99-99", unicodedata.normalize("NFC", (x.get("tenb") or "")).lower(), x.get("kh") or "", _so_int(x.get("so"))))


def gop_trang_cuoi_html(tong, n_goc, ds, ten_file):
    """Trang cuối: liệt kê hóa đơn không phải PDF gốc (bản tool tự tạo hoặc không có PDF)."""
    import html as H
    def d(v):
        m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", v or "")
        return f"{m.group(3)}/{m.group(2)}/{m.group(1)}" if m else (v or "")
    rows = "".join(f"<tr><td>{i}</td><td>{d(x.get('ngay'))}</td><td>{H.escape(x.get('kh') or '')}</td><td>{H.escape(str(x.get('so') or '').lstrip('0') or '0')}</td>"
                   f"<td>{H.escape(x.get('tenb') or x.get('file') or '')}</td><td>{H.escape(x['_gop_ghi'])}</td></tr>" for i, x in enumerate(ds, 1))
    n_tt = sum(1 for x in ds if x["_gop_loai"] == "tu_tao"); n_th = len(ds) - n_tt
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
body{{font-family:Arial,sans-serif;font-size:11.5px;color:#111}} h1{{font-size:16px;margin:0 0 6px}} p{{margin:4px 0}}
table{{border-collapse:collapse;width:100%;margin-top:10px}} th,td{{border:1px solid #999;padding:4px 6px;text-align:left;vertical-align:top}} th{{background:#eee}}
</style></head><body><h1>Danh sách hóa đơn không phải PDF gốc trong file gộp</h1>
<p>File: {H.escape(ten_file)}</p>
<p>Tổng {tong} hóa đơn: {n_goc} PDF gốc của người bán, {n_tt} bản tool tự tạo từ dữ liệu trang thuế, {n_th} không có file PDF (không có trong file gộp).</p>
<table><tr><th>STT</th><th>Ngày</th><th>Ký hiệu</th><th>Số</th><th>Người bán</th><th>Ghi chú</th></tr>{rows}</table></body></html>"""


def la_ban_tu_tao(rd):
    """PDF do chính tool dựng (từ XML hoặc dữ liệu trang thuế) có dòng ghi chú riêng; PDF khác coi là bản của người bán."""
    try:
        idx = {0, len(rd.pages) - 1}
        t = unicodedata.normalize("NFC", " ".join((rd.pages[i].extract_text() or "") for i in idx))
        t = re.sub(r"\s+", " ", t).lower()
        return "dựng từ file xml" in t or "do tool dựng lại" in t
    except Exception:
        return False


def gop_pdf(items, out_dir, html_to_pdf, log=print, sheet="Bảng kê hóa đơn"):
    """Gộp PDF của các hóa đơn (mỗi item có 'pdfp' = đường dẫn PDF, 'goc' = True nếu là PDF gốc) thành 1 file theo thứ tự ngày.
    html_to_pdf(html_path, pdf_path) dựng trang cuối. -> dict kết quả."""
    from pypdf import PdfReader, PdfWriter
    import tempfile, shutil
    # Hóa đơn không có XML (ngân hàng, Petrolimex...): ngày suy từ tên file sớm hơn 1 ngày -> lấy Ngày lập trong Bảng kê
    bk = {}
    for x in items:
        xp = x.get("path")
        if (xp and Path(xp).exists()) or not x.get("pdfp"): continue
        d = Path(x["pdfp"]).parent
        if d not in bk:
            try: bk[d] = excel_read_rows(d, sheet)
            except Exception: bk[d] = {}
        ng = (bk[d].get(x.get("file") or Path(x["pdfp"]).stem) or {}).get("ngay")
        if ng: x["ngay"] = ng
    items = gop_sap_xep([x for x in items if x.get("ngay") or x.get("pdfp")])
    if not items: raise LoiTai("không có hóa đơn nào để gộp")
    ngays = sorted(x["ngay"][:10] for x in items if re.match(r"^\d{4}-\d{2}-\d{2}", x.get("ngay") or ""))
    ten = f"pdf_goc_gop_{ngays[0]}_{ngays[-1]}.pdf" if ngays else "pdf_goc_gop.pdf"
    out = Path(out_dir) / ten
    w = PdfWriter(); ds = []; n_goc = 0; trang = 0
    for x in items:
        p = Path(x["pdfp"]) if x.get("pdfp") else None
        if not p or not p.exists():
            x["_gop_loai"] = "thieu"; x["_gop_ghi"] = "Không có file PDF"; ds.append(x); continue
        try:
            rd = PdfReader(str(p))
            for pg in rd.pages: w.add_page(pg)
            trang += len(rd.pages)
        except Exception as e:
            log(f"Gộp PDF: không đọc được {p.name} ({type(e).__name__}: {str(e)[:100]})")
            x["_gop_loai"] = "thieu"; x["_gop_ghi"] = "File PDF bị lỗi, không đọc được"; ds.append(x); continue
        if x.get("goc") or not la_ban_tu_tao(rd): n_goc += 1
        else: x["_gop_loai"] = "tu_tao"; x["_gop_ghi"] = "Bản tool tự tạo (không phải PDF gốc)"; ds.append(x)
    if trang == 0: raise LoiTai("không có file PDF nào để gộp. Hãy tải PDF gốc hoặc dựng PDF từ XML trước")
    if ds:
        tmp = Path(tempfile.mkdtemp(prefix="hddt_gop_"))
        try:
            h = tmp / "trang_cuoi.html"; h.write_text(gop_trang_cuoi_html(len(items), n_goc, ds, ten), encoding="utf-8")
            pc = tmp / "trang_cuoi.pdf"; html_to_pdf(h, pc)
            rd = PdfReader(str(pc))
            for pg in rd.pages: w.add_page(pg)
            trang += len(rd.pages)
        finally: shutil.rmtree(tmp, ignore_errors=True)
    buf = io.BytesIO()
    try: w.compress_identical_objects(remove_identicals=True, remove_orphans=True)
    except Exception: pass
    w.write(buf)
    save_atomic(out, buf.getvalue())
    n_tt = sum(1 for x in ds if x["_gop_loai"] == "tu_tao")
    return {"file": str(out), "ten": ten, "tong": len(items), "goc": n_goc, "tu_tao": n_tt, "thieu": len(ds) - n_tt, "trang": trang, "kb": len(buf.getvalue()) // 1024}


# ───────────── Cột "PDF gốc" trong Excel ─────────────
COL = "PDF gốc"
FILL = {"Đã tải": "DCFCE7", "Cần captcha": "FEF3C7", "Lỗi": "FEE2E2", "Chưa hỗ trợ": "E5E7EB", "Không có XML": "E5E7EB"}


def fill_of(v):
    v = str(v or "")
    for k, c in FILL.items():
        if v.startswith(k): return c
    return None


def status_text(kind, ten="", why=""):
    if kind == "ok": return f"Đã tải – {ten} ({datetime.now():%d/%m/%Y})"
    if kind == "captcha": return f"Cần captcha – {ten}"
    if kind == "none": return "Chưa hỗ trợ – " + ten + (f" ({why})" if why else "")
    if kind == "noxml": return "Không có XML"
    return "Lỗi: " + why


def excel_books(folder, sheet):
    out = []
    for p in sorted(Path(folder).glob("*.xlsx")):
        if p.name.startswith(("~$", "~tmp_")) or re.search(r"- Gộp( \(\d+\))?\.xlsx$", unicodedata.normalize("NFC", p.name)): continue   # file gộp quý/năm chứa hóa đơn của thư mục khác
        out.append(p)
    return out


def excel_read_status(folder, sheet):
    """{tên file: giá trị cột PDF gốc} và {tên file: có trong Bảng kê} của các file Excel trong thư mục."""
    from openpyxl import load_workbook
    st, names = {}, set()
    for p in excel_books(folder, sheet):
        try:
            wb = load_workbook(p, read_only=True)
            if sheet not in wb.sheetnames: wb.close(); continue
            it = wb[sheet].iter_rows(values_only=True)
            hdr = [str(x or "").strip() for x in next(it, [])]
            if "Tên file" not in hdr: wb.close(); continue
            fi = hdr.index("Tên file"); ci = hdr.index(COL) if COL in hdr else None
            for row in it:
                if fi < len(row) and row[fi]:
                    names.add(str(row[fi]))
                    if ci is not None and ci < len(row) and row[ci]: st[str(row[fi])] = str(row[ci])
            wb.close()
        except Exception: continue
    return st, names


def _ngay_iso(v):
    """Ô Ngày lập trong Excel (kiểu ngày, hoặc chữ dd/mm/yyyy, yyyy-mm-dd) -> 'YYYY-MM-DD' hoặc ''."""
    if v is None or v == "": return ""
    if hasattr(v, "strftime"): return v.strftime("%Y-%m-%d")
    t = str(v).strip()
    m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})", t)
    if m: return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", t)
    return m.group(0) if m else ""


def excel_read_rows(folder, sheet):
    """{tên file: {mau, kh, so, ngay, mstb, tenb}} từ Bảng kê (dùng cho hóa đơn không có XML, vd. hóa đơn ký hiệu K)."""
    from openpyxl import load_workbook
    out = {}
    for p in excel_books(folder, sheet):
        try:
            wb = load_workbook(p, read_only=True)
            if sheet not in wb.sheetnames: wb.close(); continue
            it = wb[sheet].iter_rows(values_only=True)
            hdr = [str(x or "").strip() for x in next(it, [])]
            if "Tên file" not in hdr: wb.close(); continue
            ix = {k: (hdr.index(k) if k in hdr else None) for k in ("Tên file", "Mẫu số", "Ký hiệu", "Số hóa đơn", "MST người bán", "Tên người bán", "Ngày lập")}
            g = lambda row, k: (str(row[ix[k]]).strip() if ix[k] is not None and ix[k] < len(row) and row[ix[k]] is not None else "")
            for row in it:
                f = g(row, "Tên file")
                if f:
                    nl = row[ix["Ngày lập"]] if ix["Ngày lập"] is not None and ix["Ngày lập"] < len(row) else None
                    out[f] = {"mau": g(row, "Mẫu số"), "kh": g(row, "Ký hiệu"), "so": g(row, "Số hóa đơn"), "mstb": g(row, "MST người bán"), "tenb": g(row, "Tên người bán"), "ngay": _ngay_iso(nl)}
            wb.close()
        except Exception: continue
    return out


def excel_write_status(folder, sheet, updates, log=print):
    """Ghi trạng thái vào cột PDF gốc. File cũ chưa có cột thì thêm cột ở cuối (không chèn giữa để khỏi làm lệch công thức).
    -> (số dòng đã ghi, danh sách cảnh báo)."""
    from openpyxl import load_workbook
    from openpyxl.styles import PatternFill
    from copy import copy
    n, warn = 0, []
    for p in excel_books(folder, sheet):
        try: wb = load_workbook(p)
        except PermissionError: warn.append(f"Không mở được {p.name} (đang mở trong Excel?)"); continue
        except Exception as e: log(f"Bỏ qua {p.name}: {e}"); continue
        if sheet not in wb.sheetnames: continue
        ws = wb[sheet]
        hdr = [str(c.value or "").strip() for c in ws[1]]
        while hdr and not hdr[-1]: hdr.pop()
        if "Tên file" not in hdr: continue
        fc = hdr.index("Tên file") + 1
        rows = [r for r in range(2, ws.max_row + 1) if str(ws.cell(r, fc).value or "") in updates]
        if not rows: continue
        if COL in hdr: cc = hdr.index(COL) + 1
        else:
            cc = len(hdr) + 1; h = ws.cell(1, cc, COL); src = ws.cell(1, fc)
            h.font, h.fill, h.alignment, h.border = copy(src.font), copy(src.fill), copy(src.alignment), copy(src.border)
            ws.column_dimensions[h.column_letter].width = 34
        for r in rows:
            v = updates[str(ws.cell(r, fc).value)]; c = ws.cell(r, cc, v); f = fill_of(v)
            c.fill = PatternFill("solid", fgColor=f) if f else PatternFill()
        tmp = p.with_name("~tmp_" + uuid.uuid4().hex[:6] + ".xlsx")      # tên ngắn: tên dài cộng thêm tiền tố có thể vượt giới hạn 260 ký tự của Windows
        try:
            wb.save(tmp); os.replace(tmp, p); n += len(rows)
        except PermissionError:
            warn.append(f"Chưa ghi được cột PDF gốc vào {p.name} vì file đang mở trong Excel. Đóng file rồi bấm tải lại, các PDF đã tải sẽ được ghi nhận lại.")
            try: tmp.unlink()
            except Exception: pass
    return n, warn
