{
    'name': 'F&B Customer Care CRM',
    'version': '1.0',
    'summary': 'Hệ thống quản lý chăm sóc khách hàng chuyên sâu cho chuỗi F&B',
    'sequence': 10,
    'description': """
        Đồ án tốt nghiệp Hệ thống thông tin.
        Tính năng cốt lõi:
        - Quản lý Ticket chăm sóc khách hàng.
        - Tự động hóa lịch chăm sóc.
        - Đo lường CSAT/NPS.
        - Phân loại khách hàng dựa trên dữ liệu POS/Sales.
    """,
    'category': 'Sales/CRM',
    'author': 'Tran Le Gia Bao',
    'website': '',
    'license': 'LGPL-3',

    'depends': [
        'base',
        'contacts',
        'crm',
        'point_of_sale',
        'mail'
    ],

    'data': [
        # Nạp Nhóm quyền trước
        'security/security.xml',
        # Nạp bảng phân quyền CRUD sau
        'security/ir.model.access.csv',

        # Nạp dữ liệu cấu hình mặc định (Seed Data & Sequences)
        'data/fnb_default_data.xml',
        'data/sequence_data.xml',

        # Nạp data mẫu (Stages)
        'data/ticket_stage_data.xml',
        'data/cron_data.xml',
        'data/pos_mail_template_data.xml',
        'report/branch_qr_standee_report.xml',

        # Các file View (Cần tuân thủ thứ tự: Master data -> Transaction -> Menu)
        'views/fnb_branch_views.xml',
        'views/pos_config_views.xml',
        'views/customer_tier_views.xml',
        'views/downgrade_rule_views.xml',
        'views/archive_request_views.xml',
        'views/ticket_stage_views.xml',  # Đã bổ sung file quản lý Stage
        'views/ticket_type_views.xml',
        'views/survey_views.xml',
        'views/ticket_views.xml',
        'views/res_partner_views.xml',
        'views/quick_ticket_wizard_views.xml',
        'views/callback_wizard_views.xml',
        'views/kpi_target_views.xml',
        'views/res_config_settings_views.xml',
        'views/operational_config_views.xml',
        'views/pos_order_views.xml',
        'views/care_console_views.xml',
        'views/executive_dashboard_views.xml',
        'views/menu_views.xml',          # Menu load cuối cùng để gọi các action
    ],

    'demo': [],
    'assets': {
        'point_of_sale._assets_pos': [
            'crm_fnb_customer_care/static/src/app/**/*',
        ],
        'web.assets_backend': [
            'crm_fnb_customer_care/static/src/care_console/**/*',
            'crm_fnb_customer_care/static/src/ticket_resolution/**/*',
            'crm_fnb_customer_care/static/src/executive_dashboard/tokens.css',
            'crm_fnb_customer_care/static/src/executive_dashboard/**/*',
        ],
    },
    'installable': True,
    'application': True,
    'auto_install': False,
    'post_init_hook': 'post_init_hook',
}
