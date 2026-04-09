from flask import Flask, request, jsonify, Response, render_template
import psycopg2
import pandas as pd
import matplotlib.pyplot as plt
import io
import calendar

app = Flask(__name__)


def get_db_connection():
    conn = psycopg2.connect(
    dbname="jhu",
    user="jhu",
    password="jhu123",
    host="postgres",
    port="5432")
    return conn


@app.route("/")
def home():
    """
    Root endpoint providing an overview of the available API routes
    """
    
    return jsonify({
        "message": "Welcome to the NYC Air Quality, Mobility and Safety Data API",
        "endpoints": [
            "/aqi/monthly_average/<int:year>",
            "/traffic/volume_by_segment/<int:year>/<int:month>",
            "/crashes/summary/<int:year>/<int:month>",
            "/aqi-vs-traffic-plot",
            "/mta-vs-aqi-plot/<int:year>"
        ]
    })
    

@app.route("/aqi/monthly_average/<int:year>", methods=["GET"])
def get_monthly_avg_aqi(year):
    """
    Returns the average monthly AQI for a given year
    """
    
    # Connect to PostgreSQL
    conn = get_db_connection()
    query = """
        SELECT 
            EXTRACT(MONTH FROM dt) AS month, 
            AVG(aqi) AS avg_aqi
        FROM final_project.aqi
        WHERE EXTRACT(YEAR FROM dt) = %s
        GROUP BY EXTRACT(MONTH FROM dt)
        ORDER BY month;
    """
    df = pd.read_sql(query, conn, params=(year,))
    
    conn.close()

    if df.empty:
        return jsonify({
            "message": f"No AQI data found for {year}."
        }), 404

    # Convert month to integers and map it to calendar month names
    df['month'] = df['month'].astype(int)  # Ensure month is an integer
    df['month'] = df['month'].apply(lambda x: calendar.month_name[x])

    # Return data as JSON
    return jsonify(df.to_dict(orient="records"))


@app.route("/traffic/volume_by_segment/<int:year>/<int:month>", methods=["GET"])
def traffic_by_segment(year, month):
    """
    Returns top 10 streets by traffic volume
    for the specified year and month
    """
    
    # Connect to PostgreSQL
    conn = get_db_connection()
    query = """
        SELECT rs.street, SUM(to2.vol) AS total_volume
        FROM final_project.traffic_observations to2
        JOIN final_project.road_segments rs 
            ON to2.segment_uid = rs.segment_uid
        WHERE EXTRACT(MONTH FROM to2.datetime) = %s
            AND EXTRACT(YEAR FROM to2.datetime) = %s
        GROUP BY rs.street
        ORDER BY total_volume DESC
        LIMIT 10;
    """
    
    # Pass the year and month as parameters to the SQL query
    df = pd.read_sql(query, conn, params=(month, year))
    conn.close()

    if df.empty:
        return jsonify({
            "message": f"No traffic data found for {calendar.month_name[month]} {year}."
        }), 404
    
    # Return the data as JSON
    return jsonify(df.to_dict(orient="records"))




@app.route("/crashes/summary/<int:year>/<int:month>", methods=["GET"])
def crash_summary(year, month):
    """
    Returns the total number of injuries and fatalities in traffic crashes
    for a given year and month.
    """
    
    conn = get_db_connection()

    query = """
        SELECT EXTRACT(YEAR FROM crash_datetime) AS year,
               EXTRACT(MONTH FROM crash_datetime) AS month,
               SUM(total_injured) AS total_injured,
               SUM(total_killed) AS total_killed
        FROM final_project.crash_casualties
        WHERE EXTRACT(YEAR FROM crash_datetime) = %s
          AND EXTRACT(MONTH FROM crash_datetime) = %s
        GROUP BY year, month
        ORDER BY year DESC, month DESC;
    """

    df = pd.read_sql(query, conn, params=(year, month))
    conn.close()

    if df.empty:
        return jsonify({
            "message": f"No crash data found for {calendar.month_name[month]} {year}."
        }), 404

    df["month"] = df["month"].astype(int).apply(lambda x: calendar.month_name[x])
    return jsonify(df.to_dict(orient="records"))



@app.route("/aqi-vs-traffic-plot/<int:year>", methods=["GET"])
def plot_aqi_vs_traffic(year):
    """ 
    Generates and returns a plot comparing AQI and Manhattan traffic volume
    on a daily basis for the specified year
    """
    
    # Connect to PostgreSQL
    conn = get_db_connection()

    # SQL query using segment_uids from Manhattan, with the year filter
    query = """
        SELECT 
            DATE(a.dt) AS date,
            ROUND(AVG(CAST(a.aqi AS NUMERIC)), 2) AS avg_aqi,
            SUM(CAST(t.vol AS NUMERIC)) AS total_traffic_volume
        FROM 
            final_project.aqi a
        JOIN 
            final_project.traffic_observations t
            ON DATE(a.dt) = DATE(t.datetime)
        WHERE 
            t.segment_uid IN (
                SELECT segment_uid
                FROM final_project.road_segments
                WHERE boro = 'Manhattan'
            )
            AND EXTRACT(YEAR FROM a.dt) = %s
        GROUP BY 
            DATE(a.dt)
        ORDER BY 
            date;
    """

    # Load data into DataFrame
    df = pd.read_sql(query, conn, params=(year,))
    conn.close()

    if df.empty:
        return jsonify({
            "message": f"No data found for {year}."
        }), 404

    # Convert date and clean data
    df['date'] = pd.to_datetime(df['date'])
    df['avg_aqi'] = pd.to_numeric(df['avg_aqi'], errors='coerce')
    df['total_traffic_volume'] = pd.to_numeric(df['total_traffic_volume'], errors='coerce')
    df.dropna(inplace=True)

    # Plot with dual y-axes
    fig, ax1 = plt.subplots(figsize=(10, 6))

    color1 = 'tab:blue'
    ax1.set_xlabel('Date')
    ax1.set_ylabel('Traffic Volume (Manhattan)', color=color1)
    ax1.plot(df['date'], df['total_traffic_volume'], color=color1, label='Traffic Volume')
    ax1.tick_params(axis='y', labelcolor=color1)

    ax2 = ax1.twinx()
    color2 = 'tab:red'
    ax2.set_ylabel('Average AQI', color=color2)
    ax2.plot(df['date'], df['avg_aqi'], color=color2, label='Average AQI')
    ax2.tick_params(axis='y', labelcolor=color2)

    plt.title(f"Manhattan Traffic Volume and AQI Over Time for {year}")
    fig.tight_layout()

    # Save to buffer
    buf = io.BytesIO()
    plt.savefig(buf, format='png')
    buf.seek(0)
    plt.close()

    # Return image as a response
    return Response(buf.getvalue(), mimetype='image/png')



@app.route("/mta-vs-aqi-plot/<int:year>")
def plot_mta_vs_aqi(year):
    """
    Generates and returns a plot comparing MTA ridership and average AQI
    on a daily basis for the specified year.
    """
    # Connect to PostgreSQL
    conn = get_db_connection()

    # SQL query for MTA Ridership vs AQI (filter for the specified year)
    query = f"""
        SELECT 
            DATE(a.dt) AS date,
            ROUND(AVG(CAST(a.aqi AS NUMERIC)), 2) AS avg_aqi,
            SUM(CAST(m.count AS NUMERIC)) AS total_mta_ridership
        FROM 
            final_project.aqi a
        JOIN 
            final_project.mta m
            ON DATE(a.dt) = DATE(m.date)
        WHERE 
            EXTRACT(YEAR FROM a.dt) = {year}  -- filter for the specified year
        GROUP BY 
            DATE(a.dt)
        ORDER BY 
            date;
    """

    # Load into DataFrame
    df = pd.read_sql(query, conn, params=(year,))
    conn.close()

    if df.empty:
        return jsonify({
            "message": f"No data found for {year}."
        }), 404
    

    # Convert date and clean data
    df['date'] = pd.to_datetime(df['date'])
    df['avg_aqi'] = pd.to_numeric(df['avg_aqi'], errors='coerce')
    df['total_mta_ridership'] = pd.to_numeric(df['total_mta_ridership'], errors='coerce')
    df.dropna(inplace=True)

    # Plot with dual y-axes
    fig, ax1 = plt.subplots(figsize=(10, 6))

    color1 = 'tab:blue'
    ax1.set_xlabel('Date')
    ax1.set_ylabel('MTA Ridership', color=color1)
    ax1.plot(df['date'], df['total_mta_ridership'], color=color1, label='MTA Ridership')
    ax1.tick_params(axis='y', labelcolor=color1)

    ax2 = ax1.twinx()  # secondary y-axis for AQI
    color2 = 'tab:red'
    ax2.set_ylabel('Average AQI', color=color2)
    ax2.plot(df['date'], df['avg_aqi'], color=color2, label='Average AQI')
    ax2.tick_params(axis='y', labelcolor=color2)

    plt.title(f"MTA Ridership and AQI in {year}")
    fig.tight_layout()

    # Save to buffer
    buf = io.BytesIO()
    plt.savefig(buf, format='png')
    buf.seek(0)
    plt.close()

    return Response(buf.getvalue(), mimetype='image/png')


if __name__ == '__main__':
    port = 8002
    app.run(debug=True, port=port)