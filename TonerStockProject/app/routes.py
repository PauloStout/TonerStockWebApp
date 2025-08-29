import asyncio
import sqlite3
from flask import render_template, request, redirect, url_for
from app import app
import main

@app.route('/', methods=['GET', 'POST'])
def index():
    db_path      = main.get_db_path()
    printers     = main.get_all_printers()
    out_of_stock = main.get_out_of_stock_toners()

    # Fetch full toner rows (name, qty, urls)
    with sqlite3.connect(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT Toner_Name, Toner_Qty, Toner_Url_Single, Toner_Url_Double, Toner_Url_Multi
            FROM toner_table
        """)
        toners = cursor.fetchall()

    # Build a map toner_name → list of (printer_name, printer_model, printer_ip)
    printers_map = {
        row[0]: main.get_printers_by_toner(row[0])
        for row in toners
    }

    # read any selector values
    selected_printer = request.values.get('printer')
    selected_toner   = request.values.get('toner')

    # handle the + / − actions
    form_toner = request.form.get('toner_name')
    action     = request.form.get('action')
    if form_toner and action:
        with sqlite3.connect(db_path) as conn:
            cur = conn.cursor()
            if action == 'add':
                cur.execute(
                    "UPDATE toner_table SET Toner_Qty = Toner_Qty + 1 WHERE Toner_Name = ?",
                    (form_toner,)
                )
            else:
                cur.execute(
                    "UPDATE toner_table SET Toner_Qty = Toner_Qty - 1 "
                    "WHERE Toner_Name = ? AND Toner_Qty > 0",
                    (form_toner,)
                )
            conn.commit()

        # reload with same selector
        if selected_printer:
            return redirect(url_for('index', printer=selected_printer))
        if selected_toner:
            return redirect(url_for('index', toner=selected_toner))
        return redirect(url_for('index'))

    # Printer selected → show its toners
    if selected_printer:
        sel_toners, ip, loc = main.get_selected_toners(selected_printer)
        return render_template(
            'index.html',
            printers=printers,
            toners=toners,
            selected_toners=sel_toners,
            selected_printer=selected_printer,
            printer_ip=ip,
            location=loc,
            out_of_stock_toners=out_of_stock,
            toner_list=toners,
            selected_toner=None,
            printers_for_toner=None,
            printers_per_toner=printers_map
        )

    # Toner selected → show its printers
    if selected_toner:
        printers_for_toner = main.get_printers_by_toner(selected_toner)
        return render_template(
            'index.html',
            printers=printers,
            toners=toners,
            selected_toners=None,
            selected_printer=None,
            printer_ip=None,
            location=None,
            out_of_stock_toners=out_of_stock,
            toner_list=toners,
            selected_toner=selected_toner,
            printers_for_toner=printers_for_toner,
            printers_per_toner=printers_map
        )

    # Default: show all toners
    return render_template(
        'index.html',
        printers=printers,
        toners=toners,
        selected_toners=None,
        selected_printer=None,
        printer_ip=None,
        location=None,
        out_of_stock_toners=out_of_stock,
        toner_list=toners,
        selected_toner=None,
        printers_for_toner=None,
        printers_per_toner=printers_map
    )

@app.route('/toner-details')
def toner_details():
    db_path = main.get_db_path()
    with sqlite3.connect(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT Toner_Name, Toner_Qty, Toner_Url_Single, Toner_Url_Double, Toner_Url_Multi
            FROM toner_table
        """)
        toners = cursor.fetchall()
    return render_template('toner_details.html', toners=toners)

@app.route('/snmp')
def snmp_table():
    # gather your SNMP data
    data = asyncio.run(main.get_printer_data())
    return render_template("snmpTable.html", printers=data)


if __name__ == '__main__':
    app.run(host="0.0.0.0", port=3000)
