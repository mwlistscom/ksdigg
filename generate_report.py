import sqlite3
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.ticker import PercentFormatter
import io
import base64
import os
from dateutil import parser

# --- CONFIG ---
DB_FILE = "king_soopers_data.db"
REPORT_FILE = "king_soopers_report.html"

# --- HTML TEMPLATE ---
HTML_TEMPLATE = """
<html>
<head>
    <title>King Soopers Purchase History</title>
    <style>
        body {{ font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; margin: 40px; background-color: #f4f4f9; color: #333; }}
        .container {{ max-width: 1200px; margin: 0 auto; }}
        h1 {{ color: #2c3e50; }}
        h2 {{ color: #34495e; border-bottom: 2px solid #ddd; padding-bottom: 10px; margin-top: 50px; }}
        p {{ color: #666; }}
        
        .stats-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 20px; margin-bottom: 30px; }}
        .stat-card {{ background: white; padding: 20px; border-radius: 8px; box-shadow: 0 2px 5px rgba(0,0,0,0.05); text-align: center; }}
        .stat-val {{ display: block; font-size: 24px; font-weight: bold; color: #2980b9; }}
        .stat-label {{ font-size: 14px; color: #7f8c8d; text-transform: uppercase; letter-spacing: 1px; }}

        .graph-box {{ background: white; padding: 20px; border-radius: 8px; box-shadow: 0 2px 5px rgba(0,0,0,0.05); margin-bottom: 30px; text-align: center; }}
        .graph-caption {{ margin-top: 15px; font-size: 16px; font-weight: bold; color: #555; margin-bottom: 15px; }}
        img {{ max-width: 100%; height: auto; }}
        
        .mini-table-container {{ max_height: 150px; overflow-y: auto; border: 1px solid #eee; margin-top: 10px; }}
        .mini-table {{ width: 100%; font-size: 12px; border-collapse: collapse; }}
        .mini-table th {{ position: sticky; top: 0; background: #eee; color: #333; padding: 5px; text-align: left; }}
        .mini-table td {{ padding: 5px; border-bottom: 1px solid #f9f9f9; }}
        
        table.main-table {{ width: 100%; border-collapse: collapse; margin-bottom: 20px; background: white; box-shadow: 0 1px 3px rgba(0,0,0,0.1); }}
        table.main-table th, table.main-table td {{ text-align: left; padding: 12px; border-bottom: 1px solid #eee; }}
        table.main-table th {{ background-color: #2980b9; color: white; }}
        table.main-table tr:nth-child(even) {{ background-color: #f8f9fa; }}
        
        tr:last-child.total-row {{ font-weight: bold; background-color: #d5f5e3 !important; border-top: 2px solid #27ae60; }}
        .pos-change {{ color: #c0392b; font-weight: bold; }} 
        .neg-change {{ color: #27ae60; font-weight: bold; }} 
        .neutral {{ color: #7f8c8d; }}
    </style>
</head>
<body>
    <div class="container">
        <h1>Purchase History Report</h1>
        <p>Data Source: <b>'items' table</b> (Actual Receipts) | Generated: {date}</p>

        <div class="stats-grid">
            <div class="stat-card"><span class="stat-val">{total_items}</span><span class="stat-label">Items Purchased</span></div>
            <div class="stat-card"><span class="stat-val">{unique_products}</span><span class="stat-label">Unique Products</span></div>
            <div class="stat-card"><span class="stat-val">{total_spend}</span><span class="stat-label">Total Spent</span></div>
            <div class="stat-card"><span class="stat-val">{date_range}</span><span class="stat-label">Timeframe</span></div>
        </div>

        <h2>1. Spending Analysis (Pareto Chart)</h2>
        <p><b>Grouping Applied:</b> Milk and Eggs are grouped by category. Meats over $30 are grouped as "Premium Meat".</p>
        <div class="graph-box"><img src="data:image/png;base64,{pareto_graph}"></div>

        <h2>2. Top 10 Most Frequent Items</h2>
        {top_10_table}

        <h2>3. Category Price Trends (All Time)</h2>
        <p>Trends showing the <b>Average Daily Unit Price</b> for your top categories.</p>
        <div class="graph-box"><img src="data:image/png;base64,{combined_graph}"></div>

        <h2>4. Monthly Spending</h2>
        <div class="graph-box"><img src="data:image/png;base64,{monthly_graph}"></div>

        <h2>5. Individual Item History (All Time)</h2>
        <div class="stats-grid" style="grid-template-columns: 1fr 1fr;">
            {individual_graphs}
        </div>
    </div>
</body>
</html>
"""

def fig_to_base64(plt):
    buf = io.BytesIO()
    plt.savefig(buf, format='png', bbox_inches='tight')
    buf.seek(0)
    b64 = base64.b64encode(buf.read()).decode('utf-8')
    plt.close()
    return b64

def assign_categories(df):
    """
    Applies custom category logic to the dataframe.
    """
    def pareto_grouper(row):
        name = str(row['name']).lower()
        price = row['total_price']
        
        # 1. Milk Category
        if 'milk' in name: return "Milk (Category)"
        
        # 2. Eggs Category
        if 'eggs' in name: return "Eggs (Category)"
        
        # 3. Premium Meat (> $30)
        meat_keywords = ['steak', 'beef', 'ribeye', 'sirloin', 'filet', 'roast', 'ribs', 'strip', 'loin', 'brisket', 'meat']
        if price > 30.0 and any(k in name for k in meat_keywords): return "Premium Meat (>$30)"
            
        return row['name'] # Default

    df['category'] = df.apply(pareto_grouper, axis=1)
    return df

def generate_pareto_chart(df):
    if df.empty: return ""
    
    # Group by category for Pareto
    grouped = df.groupby('category').agg(
        Total_Cost=('total_price', 'sum'),
        Qty=('quantity', 'sum')
    ).reset_index()
    
    grouped = grouped.sort_values(by='Total_Cost', ascending=False).head(10)
    grouped["cum_percentage"] = grouped["Total_Cost"].cumsum() / grouped["Total_Cost"].sum() * 100

    fig, ax1 = plt.subplots(figsize=(10, 7))
    plt.subplots_adjust(bottom=0.35) 

    x_positions = range(len(grouped))
    bars = ax1.bar(x_positions, grouped['Total_Cost'], color="#2980b9")
    
    # Qty Labels
    for rect, qty in zip(bars, grouped['Qty']):
        ax1.text(rect.get_x() + rect.get_width() / 2.0, rect.get_height(), f"Qty:{int(qty)}", ha='center', va='bottom', fontsize=9, fontweight='bold')

    ax1.set_ylabel("Total Spent ($)", color="#2980b9", fontweight='bold')
    ax1.set_xticks(x_positions)
    
    # Labels
    labels = [n[:20] + "..." if len(n) > 20 else n for n in grouped['category']]
    ax1.set_xticklabels(labels, rotation=90, ha='right', fontsize=10)

    ax2 = ax1.twinx()
    ax2.plot(x_positions, grouped['cum_percentage'], color="#c0392b", marker="D", ms=5)
    ax2.yaxis.set_major_formatter(PercentFormatter())
    ax2.set_ylim([0, 115])
    
    plt.title("Pareto Chart: Spending Distribution (With Qty)")
    plt.grid(axis='y', linestyle='--', alpha=0.5)
    return fig_to_base64(plt)

def generate_category_trend_graph(df):
    """
    Plots the price history grouped by Category.
    """
    # Identify top 5 categories by frequency to keep graph readable
    top_cats = df['category'].value_counts().head(5).index.tolist()
    
    plt.figure(figsize=(10, 6))
    
    for cat in top_cats:
        subset = df[df['category'] == cat]
        if subset.empty: continue
        
        # Calculate DAILY AVERAGE price for the category 
        # (Handles multiple items in one category bought on same day)
        daily_avg = subset.groupby('parsed_date')['unit_price'].mean().reset_index()
        
        plt.plot(daily_avg['parsed_date'], daily_avg['unit_price'], marker='o', label=cat[:20])
    
    plt.title("Price History by Category (Daily Avg)")
    plt.ylabel("Avg Unit Price ($)")
    plt.grid(True, linestyle='--', alpha=0.5)
    plt.legend(bbox_to_anchor=(1.02, 1), loc='upper left')
    plt.gca().xaxis.set_major_formatter(mdates.DateFormatter('%b %Y'))
    plt.tight_layout()
    return fig_to_base64(plt)

def generate_report():
    print(f"[*] Connecting to database '{DB_FILE}'...")
    conn = sqlite3.connect(DB_FILE)

    try:
        df = pd.read_sql_query("SELECT * FROM items", conn)
    except Exception as e:
        print(f"[!] Error: {e}")
        return
    finally:
        conn.close()

    if df.empty:
        print("[!] No receipt data found.")
        return

    print("[*] Cleaning data...")
    df['parsed_date'] = df['purchase_date'].apply(lambda x: parser.parse(str(x)) if pd.notnull(x) else None)
    df = df.dropna(subset=['parsed_date']).sort_values('parsed_date')
    
    df['total_price'] = pd.to_numeric(df['total_price'], errors='coerce').fillna(0)
    df['unit_price'] = pd.to_numeric(df['unit_price'], errors='coerce').fillna(0)
    df['quantity'] = pd.to_numeric(df['quantity'], errors='coerce').fillna(1)
    
    # 1. FILTER: Absolute Zeros
    df = df[df['unit_price'] > 0.01]

    if 'name' not in df.columns: df['name'] = "Unknown Item"
    if 'upc' not in df.columns: df['upc'] = df['name']

    # 2. FILTER: Outliers
    df['avg_price_per_upc'] = df.groupby('upc')['unit_price'].transform('mean')
    df = df[df['unit_price'] > (df['avg_price_per_upc'] * 0.25)].copy()
    df.drop(columns=['avg_price_per_upc'], inplace=True)

    # 3. APPLY CATEGORIES
    df = assign_categories(df)

    total_spend = df['total_price'].sum()

    # --- TOP 10 TABLE (By Frequency) ---
    top_counts = df['upc'].value_counts().head(10)
    top_upcs = top_counts.index.tolist()
    subset_top = df[df['upc'].isin(top_upcs)].copy()

    top_10_df = subset_top.groupby(['upc', 'name']).agg(
        Purchase_Count=('parsed_date', 'count'),
        Total_Cost=('total_price', 'sum'),
        Avg_Price=('unit_price', 'mean'),
        Current_Price=('unit_price', lambda x: x.iloc[-1])
    ).reset_index()

    top_10_df['% vs Avg'] = ((top_10_df['Current_Price'] - top_10_df['Avg_Price']) / top_10_df['Avg_Price']) * 100
    top_10_df = top_10_df.sort_values('Purchase_Count', ascending=False)

    # --- PARETO ---
    print("[*] Generating Pareto Chart...")
    pareto_b64 = generate_pareto_chart(df)

    # --- TOTALS ROW ---
    sum_current = top_10_df['Current_Price'].sum()
    sum_avg = top_10_df['Avg_Price'].sum()
    total_pct_diff = ((sum_current - sum_avg) / sum_avg) * 100 if sum_avg > 0 else 0

    totals_row = pd.DataFrame([{
        'name': 'TOTALS (Top 10 Basket)', 'upc': '', 
        'Purchase_Count': top_10_df['Purchase_Count'].sum(),
        'Total_Cost': top_10_df['Total_Cost'].sum(),
        'Avg_Price': sum_avg, 'Current_Price': sum_current, '% vs Avg': total_pct_diff
    }])
    top_10_df = pd.concat([top_10_df, totals_row], ignore_index=True)

    # --- FORMATTING ---
    def format_pct(val):
        if pd.isna(val) or val == '': return "-"
        if abs(val) < 0.1: return '<span class="neutral">0.0%</span>'
        color = "pos-change" if val > 0 else "neg-change"
        sign = "+" if val > 0 else ""
        return f'<span class="{color}">{sign}{val:.1f}%</span>'

    top_10_df['% vs Avg'] = top_10_df['% vs Avg'].apply(format_pct)
    for col in ['Total_Cost', 'Avg_Price', 'Current_Price']:
        top_10_df[col] = top_10_df[col].apply(lambda x: f"${x:,.2f}")

    top_10_df = top_10_df.rename(columns={
        'name': 'Item Name', 'Purchase_Count': 'Qty', 'Total_Cost': 'Total Spent',
        'Current_Price': 'Current', 'Avg_Price': 'Avg'
    })
    
    html_table = top_10_df[['Item Name', 'Qty', 'Total Spent', 'Avg', 'Current', '% vs Avg']].to_html(index=False, classes='main-table', border=0, escape=False)
    html_table = html_table.replace('<tr>\n      <td>TOTALS', '<tr class="total-row">\n      <td>TOTALS')

    # --- GRAPHS ---
    print("[*] Generating Graphs...")
    
    # 1. Combined Trend (BY CATEGORY)
    combined_b64 = generate_category_trend_graph(df)

    # 2. Monthly Spend
    df['month'] = df['parsed_date'].dt.to_period('M')
    monthly_spend = df.groupby('month')['total_price'].sum()
    plt.figure(figsize=(10, 5))
    monthly_spend.plot(kind='bar', color='#27ae60', width=0.8)
    plt.title("Total Monthly Spending")
    plt.ylabel("Total ($)")
    plt.xlabel("Month")
    plt.xticks(rotation=45)
    plt.grid(axis='y', alpha=0.3)
    plt.tight_layout()
    monthly_b64 = fig_to_base64(plt)

    # 3. Individual Items
    individual_html = ""
    for upc in top_upcs:
        subset = df[df['upc'] == upc].sort_values('parsed_date')
        if subset.empty: continue
        name = subset.iloc[0]['name']
        
        plt.figure(figsize=(6, 4))
        plt.plot(subset['parsed_date'], subset['unit_price'], marker='o', linestyle='-', color='#e67e22')
        plt.title(name[:35])
        plt.grid(True, alpha=0.3)
        plt.gca().xaxis.set_major_formatter(mdates.DateFormatter('%b %Y'))
        plt.xticks(rotation=45)
        plt.tight_layout()
        b64 = fig_to_base64(plt)

        start_p = subset.iloc[0]['unit_price']
        end_p = subset.iloc[-1]['unit_price']
        diff = end_p - start_p
        
        if diff > 0.01:
            change_text = f"Current Price is ${abs(diff):.2f} HIGHER (+{ (diff/start_p)*100 :.1f}%)"
            text_class = "pos-change"
        elif diff < -0.01:
            change_text = f"Current Price is ${abs(diff):.2f} LOWER ({ (diff/start_p)*100 :.1f}%)"
            text_class = "neg-change"
        else:
            change_text = "Price remained stable."
            text_class = "neutral"

        # Mini Table (1 per month)
        mini_df = subset[['parsed_date', 'unit_price']].copy()
        mini_df['MonthKey'] = mini_df['parsed_date'].dt.to_period('M')
        mini_df = mini_df.sort_values('parsed_date', ascending=False)
        mini_df = mini_df.drop_duplicates(subset='MonthKey', keep='first')
        mini_df['Date'] = mini_df['parsed_date'].dt.strftime('%Y-%m-%d')
        mini_df['Price'] = mini_df['unit_price'].apply(lambda x: f"${x:.2f}")
        mini_table_html = mini_df[['Date', 'Price']].to_html(index=False, classes='mini-table', border=0)

        individual_html += f"""
        <div class="graph-box">
            <img src="data:image/png;base64,{b64}">
            <div class="graph-caption {text_class}">{change_text}</div>
            <div class="mini-table-container">{mini_table_html}</div>
        </div>
        """

    # --- SAVE ---
    print(f"[*] Saving report to {REPORT_FILE}...")
    html = HTML_TEMPLATE.format(
        date=pd.Timestamp.now().strftime("%Y-%m-%d"),
        total_items=len(df),
        unique_products=df['upc'].nunique(),
        total_spend=f"${total_spend:,.2f}",
        date_range=f"{df['parsed_date'].min().date()} to {df['parsed_date'].max().date()}",
        top_10_table=html_table,
        pareto_graph=pareto_b64,
        combined_graph=combined_b64,
        monthly_graph=monthly_b64,
        individual_graphs=individual_html
    )

    with open(REPORT_FILE, "w", encoding="utf-8") as f:
        f.write(html)
    
    print(f"[+] Report created! Open '{REPORT_FILE}' in your browser.")

if __name__ == "__main__":
    generate_report()