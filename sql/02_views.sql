-- KPI layer. A BI tool (Power BI, Metabase, Superset, Tableau) connects to these views only.
-- Business rule: revenue = net revenue of lines with status = 'completed'.
-- Daily grain by dimension keeps the views additive, so any date range can be re-aggregated.
-- On PostgreSQL with large data, convert these to MATERIALIZED VIEWS and REFRESH after each load.

DROP VIEW IF EXISTS vw_daily_kpis;
CREATE VIEW vw_daily_kpis AS
SELECT
    order_date,
    COUNT(DISTINCT order_id)                                              AS total_orders,
    COUNT(DISTINCT CASE WHEN status = 'completed' THEN order_id END)      AS completed_orders,
    COUNT(DISTINCT CASE WHEN status = 'cancelled' THEN order_id END)      AS cancelled_orders,
    COUNT(DISTINCT CASE WHEN status = 'returned'  THEN order_id END)      AS returned_orders,
    COUNT(DISTINCT CASE WHEN status = 'completed' THEN customer_id END)   AS unique_customers,
    COALESCE(SUM(CASE WHEN status = 'completed' THEN quantity END), 0)    AS units,
    COALESCE(SUM(CASE WHEN status = 'completed' THEN net_revenue END), 0) AS revenue,
    ROUND(1.0 * COALESCE(SUM(CASE WHEN status = 'completed' THEN net_revenue END), 0)
          / NULLIF(COUNT(DISTINCT CASE WHEN status = 'completed' THEN order_id END), 0), 2)
                                                                          AS avg_order_value
FROM fact_sales
GROUP BY order_date;

DROP VIEW IF EXISTS vw_sales_by_category_daily;
CREATE VIEW vw_sales_by_category_daily AS
SELECT order_date, category,
       COUNT(DISTINCT order_id) AS orders,
       SUM(quantity)            AS units,
       SUM(net_revenue)         AS revenue
FROM fact_sales
WHERE status = 'completed'
GROUP BY order_date, category;

DROP VIEW IF EXISTS vw_sales_by_region_daily;
CREATE VIEW vw_sales_by_region_daily AS
SELECT order_date, region,
       COUNT(DISTINCT order_id) AS orders,
       SUM(quantity)            AS units,
       SUM(net_revenue)         AS revenue
FROM fact_sales
WHERE status = 'completed'
GROUP BY order_date, region;

DROP VIEW IF EXISTS vw_sales_by_product_daily;
CREATE VIEW vw_sales_by_product_daily AS
SELECT order_date, product_id, category,
       SUM(quantity)    AS units,
       SUM(net_revenue) AS revenue
FROM fact_sales
WHERE status = 'completed'
GROUP BY order_date, product_id, category;

DROP VIEW IF EXISTS vw_monthly_pnl;
CREATE VIEW vw_monthly_pnl AS
WITH months AS (
    SELECT order_month AS month FROM fact_sales
    UNION
    SELECT expense_month AS month FROM fact_expenses
),
rev AS (
    SELECT order_month AS month, SUM(net_revenue) AS revenue
    FROM fact_sales WHERE status = 'completed' GROUP BY order_month
),
exp AS (
    SELECT expense_month AS month, SUM(amount) AS expenses
    FROM fact_expenses GROUP BY expense_month
)
SELECT
    m.month,
    COALESCE(r.revenue, 0)                                  AS revenue,
    COALESCE(e.expenses, 0)                                 AS expenses,
    COALESCE(r.revenue, 0) - COALESCE(e.expenses, 0)        AS profit,
    ROUND(100.0 * (COALESCE(r.revenue, 0) - COALESCE(e.expenses, 0))
          / NULLIF(r.revenue, 0), 2)                        AS margin_pct
FROM months m
LEFT JOIN rev r ON r.month = m.month
LEFT JOIN exp e ON e.month = m.month;

DROP VIEW IF EXISTS vw_customer_summary;
CREATE VIEW vw_customer_summary AS
SELECT
    customer_id,
    COUNT(DISTINCT order_id)  AS orders,
    SUM(net_revenue)          AS lifetime_revenue,
    MIN(order_date)           AS first_order_date,
    MAX(order_date)           AS last_order_date,
    CASE WHEN COUNT(DISTINCT order_id) > 1 THEN 1 ELSE 0 END AS is_repeat_customer
FROM fact_sales
WHERE status = 'completed'
GROUP BY customer_id;
