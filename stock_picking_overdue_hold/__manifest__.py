{
    "name": "Stock Picking Overdue Hold",
    "summary": "Hold customer deliveries while the customer has overdue invoices",
    "version": "18.0.1.0.0",
    "category": "Inventory/Inventory",
    "author": "Axel Labs",
    "website": "https://axellabs.dev",
    "license": "LGPL-3",
    "depends": ["account", "stock"],
    "data": [
        "security/stock_picking_overdue_hold_groups.xml",
        "security/stock_picking_overdue_release_security.xml",
        "security/ir.model.access.csv",
        "views/stock_picking_overdue_release_views.xml",
        "views/stock_picking_views.xml",
        "views/res_config_settings_views.xml",
    ],
    "demo": [
        "demo/res_company_demo.xml",
        "demo/res_partner_demo.xml",
        "demo/account_move_demo.xml",
        "demo/stock_picking_demo.xml",
    ],
}
