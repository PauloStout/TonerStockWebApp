import os
import sys
import asyncio
import csv
import re
import sqlite3
from pysnmp.hlapi.v3arch.asyncio.cmdgen import get_cmd
from pysnmp.hlapi.v3arch import (
    SnmpEngine,
    CommunityData,
    ContextData,
    ObjectType,
    ObjectIdentity
)
from pysnmp.hlapi.v3arch.asyncio.transport import UdpTransportTarget

# Function to get the path to the database file
def get_db_path():
    return os.path.join(os.getcwd(), 'toner_stock.db')


# Function to get all toners
def get_all_toners():
    db_path = get_db_path()
    with sqlite3.connect(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT Toner_Name, Toner_Qty FROM toner_table ORDER BY Toner_Name ASC")
        toners = cursor.fetchall()
    return toners


# NEW: Function to get all printers that use a given toner
def get_printers_by_toner(toner_name):
    db_path = get_db_path()
    with sqlite3.connect(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT p.Printer_Name, p.Printer_Model, p.Printer_IP
            FROM printer_table p
            JOIN toner_table t ON (
                p.Toner_ID_Black = t.Toner_ID OR
                p.Toner_ID_Yellow = t.Toner_ID OR
                p.Toner_ID_Cyan = t.Toner_ID OR
                p.Toner_ID_Magenta = t.Toner_ID
            )
            WHERE t.Toner_Name = ?
            ORDER BY p.Printer_Name ASC
        """, (toner_name,))
        printers = cursor.fetchall()
    return printers


# Function to get selected toners and printer details by printer name
def get_selected_toners(printer_name):
    db_path = get_db_path()
    with sqlite3.connect(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT Printer_ID, Printer_Model, Printer_IP, Printer_Location,
                   Toner_ID_Black, Toner_ID_Yellow, Toner_ID_Cyan, Toner_ID_Magenta
            FROM printer_table
            WHERE Printer_Name = ?
        """, (printer_name,))
        printer = cursor.fetchone()

        selected_toners = []
        printer_ip = None
        location = None

        if printer:
            printer_ip = printer[2]
            location = printer[3]
            toner_ids = printer[4:]
            for tid in toner_ids:
                if tid:
                    cursor.execute("""
                        SELECT Toner_Name, Toner_Qty, Toner_Url_Single,
                               Toner_Url_Double, Toner_Url_Multi
                        FROM toner_table
                        WHERE Toner_ID = ?
                    """, (tid,))
                    toner = cursor.fetchone()
                    if toner:
                        selected_toners.append(toner)
    return selected_toners, printer_ip, location


# Function to get all printers
def get_all_printers():
    db_path = get_db_path()
    with sqlite3.connect(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT Printer_Name, Printer_Model FROM printer_table ORDER BY Printer_Name ASC"
        )
        printers = cursor.fetchall()
    return printers


# Function to get out-of-stock toners
def get_out_of_stock_toners():
    db_path = get_db_path()
    with sqlite3.connect(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT Toner_Name FROM toner_table WHERE Toner_Qty = 0")
        rows = cursor.fetchall()
    return [r[0] for r in rows]


# FROM HERE ONWARDS IS FOR OID INFO GATHERING
DESC_OID_BASE = "1.3.6.1.2.1.43.11.1.1.6.1"
MAX_OID_BASE = "1.3.6.1.2.1.43.11.1.1.8.1"
LEV_OID_BASE = "1.3.6.1.2.1.43.11.1.1.9.1"
COLOURS = ("black", "cyan", "magenta", "yellow")


async def fetch_snmp(ip, oid):
    snmp_engine = SnmpEngine()
    community = CommunityData('public')
    target = await UdpTransportTarget.create((ip, 161))
    context = ContextData()

    try:
        result = await get_cmd(snmp_engine, community, target, context, ObjectType(ObjectIdentity(oid)))
        errorIndication, errorStatus, errorIndex, varBinds = result
        if errorIndication or errorStatus:
            return None
        for varBind in varBinds:
            return varBind[1].prettyPrint()
    except Exception:
        return None


async def get_printer_data():
    # Load copiers
    copiers = []
    with open('copiers.csv', newline='') as f:
        reader = csv.DictReader(f)
        for row in reader:
            copiers.append((row['copierName'], row['ip']))

    # Load OIDs
    oids = {}
    with open('snmpOIDs.csv', newline='') as f:
        reader = csv.DictReader(f)
        for row in reader:
            oids.setdefault(row['printType'], []).append(row['oid'])

    async def fetch_single_printer(name, ip):
        data = {
            'copierName': name,
            'ip': ip,
            'blackPrints': 0,
            'blackCopies': 0,
            'colourPrints': 0,
            'colourCopies': 0,
            'blackPerc': None,
            'cyanPerc': None,
            'magentaPerc': None,
            'yellowPerc': None
        }

        # Collect usage counters concurrently
        async def fetch_first_valid(oid_list):
            for oid in oid_list:
                value = await fetch_snmp(ip, oid)
                if value and value.isdigit():
                    return int(value)
            return 0

        data['blackPrints'] = await fetch_first_valid(oids.get('blackPrints', []))
        data['blackCopies'] = await fetch_first_valid(oids.get('blackCopies', []))
        data['colourPrints'] = await fetch_first_valid(oids.get('colourPrints', []))
        data['colourCopies'] = await fetch_first_valid(oids.get('colourCopies', []))

        data['blackTotal'] = data['blackPrints'] + data['blackCopies']
        data['colourTotal'] = data['colourPrints'] + data['colourCopies']

        # Fetch toner levels concurrently
        async def fetch_toner(idx):
            desc = await fetch_snmp(ip, f"{DESC_OID_BASE}.{idx}")
            if not desc:
                return None
            desc = desc.lower()
            level = await fetch_snmp(ip, f"{LEV_OID_BASE}.{idx}")
            if level is None or not level.lstrip("-").isdigit():
                return None
            level = int(level)
            if level < 0:
                return None
            if level > 100:
                max_val = await fetch_snmp(ip, f"{MAX_OID_BASE}.{idx}")
                if max_val and max_val.isdigit() and int(max_val) > 0:
                    perc = round((level / int(max_val)) * 100, 1)
                else:
                    perc = None
            else:
                perc = level
            return desc, perc

        toner_results = await asyncio.gather(*(fetch_toner(idx) for idx in range(1, 5)))
        supplies = [res for res in toner_results if res is not None]

        # Assign toner percentages
        found_colours = set()
        for desc, perc in supplies:
            for colour in COLOURS:
                if colour in desc:
                    data[f"{colour}Perc"] = perc
                    found_colours.add(colour)
                    break

        # Fallback for monochrome printers
        if len(supplies) == 1 and not found_colours:
            data["blackPerc"] = supplies[0][1]

        return data

    # Run all printers concurrently
    printers = await asyncio.gather(*(fetch_single_printer(name, ip) for name, ip in copiers))
    return printers

