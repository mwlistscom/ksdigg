import sqlite3
import pandas as pd

DB_FILE = "king_soopers_data.db"

def inspect():
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    
    # List all tables
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
    tables = cursor.fetchall()
    
    print(f"[*] Database: {DB_FILE}")
    print(f"[*] Found {len(tables)} tables:")
    
    for t in tables:
        table_name = t[0]
        count = pd.read_sql_query(f"SELECT COUNT(*) FROM {table_name}", conn).iloc[0,0]
        print(f"    - Table '{table_name}': {count} rows")
        
        # Print first 3 rows to check column names
        df_sample = pd.read_sql_query(f"SELECT * FROM {table_name} LIMIT 3", conn)
        print(f"      Columns: {list(df_sample.columns)}")
        if not df_sample.empty:
            print(f"      Sample Date: {df_sample.iloc[0].get('check_date', df_sample.iloc[0].get('date', 'No Date Column'))}")
        print("-" * 40)

    conn.close()

if __name__ == "__main__":
    inspect()