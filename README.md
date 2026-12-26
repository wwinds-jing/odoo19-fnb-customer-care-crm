# 🍽️ F&B Customer Care CRM (`crm_fnb_customer_care`) — Odoo 19 CE

Hệ thống **Quản lý Chăm sóc Khách hàng chuyên sâu cho chuỗi F&B** xây dựng trên nền tảng **Odoo 19 Community Edition (CE)**.

---

## ✨ Tính năng cốt lõi

- **Vòng đời Ticket 4 Giai đoạn & Động cơ cứu vãn DS-CCRE**: Tiếp nhận, phân loại sự cố, xử lý và cứu vãn khách hàng không hài lòng theo chuẩn 1-Round & Multi-BM Broadcast.
- **Phân hạng Khách hàng Hybrid Tiering**: Tự động phân hạng, theo dõi mốc năm đầu (`fnb_join_date`), sinh nhật và quy tắc hạ hạng (30 ngày) dựa trên dữ liệu POS/Sales.
- **QR Tĩnh Chi nhánh & QR Động Hóa đơn POS**: Khảo sát CSAT/NPS Mobile-First gắn theo chi nhánh (ân hạn 24h) và theo từng hóa đơn POS.
- **F&B Care Console & Lịch Chăm Sóc Định Kỳ**: Giao diện điều phối chăm sóc tập trung (OWL 2.0) hỗ trợ xử lý nhanh và tự động hóa nhắc lịch.
- **Executive Dashboard BOD**: 17 chỉ số realtime (OWL 2.0 Direct-DOM), phân quyền RBAC (OM / Branch Manager / CSKH / Admin) và 7 chỉ số KPI nhân văn (`P_HUMAN`).
- **Thiết lập Vận hành Singleton**: Cấu hình tham số vận hành tập trung, bền vững dành riêng cho Operations Manager (OM).

---

## 📂 Cấu trúc kho lưu trữ

```text
.
├── custom_addons/
│   └── crm_fnb_customer_care/   # Mã nguồn module Odoo 19 CE (Models, Views, Security, OWL Assets, Reports)
└── .gitignore                   # Loại trừ Odoo core, credentials, cache và dữ liệu ngoài phạm vi
```

---

## 🚀 Hướng dẫn cài đặt & chạy hệ thống

### 1. Yêu cầu môi trường
- **Odoo 19.0 Community Edition** (tải từ [github.com/odoo/odoo](https://github.com/odoo/odoo) nhánh `19.0`).
- **Python 3.12+** và **PostgreSQL 14+**.
- Các module Odoo phụ thuộc: `base`, `contacts`, `crm`, `point_of_sale`, `mail`.

### 2. Cấu hình `odoo.conf`
Thêm đường dẫn thư mục `custom_addons` vào `addons_path` trong file `odoo.conf` hiện có của bạn:

```ini
addons_path = /path/to/odoo-19.0/addons,/path/to/repo/custom_addons
```

### 3. Khởi chạy Odoo & Cài đặt Module
```powershell
# Khởi tạo database mới và cài đặt module crm_fnb_customer_care
python /path/to/odoo-19.0/odoo-bin -c odoo.conf -d fnb_crm_database -i crm_fnb_customer_care

# Hoặc nâng cấp module khi cập nhật mã nguồn
python /path/to/odoo-19.0/odoo-bin -c odoo.conf -d fnb_crm_database -u crm_fnb_customer_care
```

Sau khi khởi chạy, truy cập hệ thống tại `http://localhost:8069`.

---

## 📄 Giấy phép

Module `crm_fnb_customer_care` được phát hành theo giấy phép **LGPL-3** (tác giả: Tran Le Gia Bao).
