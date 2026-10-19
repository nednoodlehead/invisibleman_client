# capabilities to export data to csv / excel sheet
# uses openpxyl & csv
# examples: https://foss.heptapod.net/openpyxl/openpyxl
import os
import shutil
import openpyxl
from openpyxl.styles import Font
from openpyxl.worksheet.table import TABLESTYLES, Table, TableStyleInfo
from openpyxl.styles import Color, PatternFill
from openpyxl.formatting.rule import CellIsRule
import csv
import datetime

from openpyxl.worksheet.worksheet import Worksheet
from util.data_types import InventoryObject
from db.fetch import (
    fetch_all_for_backup,
    fetch_from_date_range,
    fetch_active_assets,
    fetch_obj_from_retired,
    fetch_obj_from_loc,
    fetch_retired_assets,
    fetch_changed_assets,
    fetch_from_date_range,
    fetch_all,
    fetch_by_loaned_date,
    fetch_all_loaned
)
import datetime
import logging
log = logging.getLogger(__name__)
# self is passed in so we can update the self.reports_export_status_content label
# in rust i would just pass the result<> up the stream, but that design pattern doesnt really fit
# too well in python. also passed in to see self.main_table

# im also not too sure if pulling from main_table or db is quicker, im assuming db is better..

# TODO refactor this file so its less redundant.. dont need 4 if csv statements

export_columns = [
    "Asset Type",
    "Manufacturer",
    "Serial Number",
    "Model",
    "Cost",
    "Assigned To",
    "Name",
    "Asset Location",
    "Asset Category",
    "Deployment Date",
    "Replacement Date",
    # retirement date would go here...
    "Notes",
    "Clouded or Local",
    "Date loaned",
    "Date to return"
]


def export_active(self, csv: bool, dir, timestamp):
    csv_or_xlsx_str = ".csv" if csv is True else ".xlsx"
    file = f"{dir}Active_assets_{timestamp}{csv_or_xlsx_str}"
    data = fetch_active_assets(self.connection)
    if csv:
        write_iter_into_csv(export_columns, data, file)
    else:  # excel export :D
        write_iter_into_excel(export_columns, data, file)
    open_explorer_at_file(self, file)


def export_retired(self, csv: bool, dir, timestamp ):
    csv_or_xlsx_str = ".csv" if csv is True else ".xlsx"
    file = f"{dir}RETIRED_{timestamp}{csv_or_xlsx_str}"
    data = fetch_obj_from_retired(self.connection)
    all_col = export_columns.copy()
    all_col.pop() # remove "UUID"
    all_col.append("Retirement Date")
    if csv:
        write_iter_into_csv(all_col, data, file)
    else:  # excel export :D
        write_iter_into_excel(all_col, data, file)
    open_explorer_at_file(self, file)


def export_loc(self, csv: bool, dir, timestamp, place: str):
    csv_or_xlsx_str = ".csv" if csv is True else ".xlsx"
    file = f"{dir}by_location{timestamp}{csv_or_xlsx_str}"
    data = fetch_obj_from_loc(self.connection, place)
    if csv:
        write_iter_into_csv(export_columns, data, file)
    else:  # excel export :D
        write_iter_into_excel(export_columns, data, file)
    open_explorer_at_file(self, file)


def export_replacementdate(self, csv: bool, dir: str, date_start, date_end, include_overdue):
    # time period is our 3, 6, 9, 12, 24 month period
    csv_or_xlsx_str = ".csv" if csv is True else ".xlsx"
    file = f"{dir}by_replacement_date{str(date_end)}{csv_or_xlsx_str}"
    print("date trying to check:", date_start, date_end)
    data = fetch_retired_assets(self.connection, date_start, date_end, include_overdue)
    if csv:
        write_iter_into_csv(export_columns, data, file)
    else:  # excel export :D
        write_iter_into_excel(export_columns, data, file)
    open_explorer_at_file(self, file)


def write_iter_into_csv(columns, iterable, filename: str):
    with open(filename, "w") as csv_file:
        wr = csv.writer(csv_file, delimiter=",")
        wr.writerow(columns)
        for item in iterable:
            wr.writerow(list(item))


def write_iter_into_excel(columns, iterable, filename: str):
    wb = openpyxl.Workbook()
    letter_list = ["a", "b", "c", "d", "e", "f", "g", "h", "i", "j", "k", "l", "m", "n", "o", "p", "q"]
    log.debug(f'len of columns:{len(columns), columns}')
    # not entire sure why -1 is needed ngl...
    row_length_to_letter = letter_list[len(columns) -1]
    active_ws = wb.active
    active_ws.append(columns)
    for row in iterable:
        log.debug(f"we're exporting row: {row}")
        # so the count must begin at 1, but if the 
        active_ws.append(row)
    for col in letter_list:
        active_ws.column_dimensions[col].width = 20
    # we add +1 because indexes start at 0 in py, but start at one in excel..
    log.debug(f'exporting until letter: {row_length_to_letter}')
    sty = TableStyleInfo(name="TableStyleDark1", showRowStripes=True)
    table = Table(displayName="exported", ref=f'A1:{row_length_to_letter}{len(iterable) +1}')
    table.tableStyleInfo = sty
    active_ws.add_table(table)
    wb.save(filename)

def write_changed_into_excel(iterable, filename, month_str):
    # for this one, we want to do some conditional formatting based on some values that we get
    # doesn't really make sense imo to stuff this into the `write_iter_into_excel` functions
    # also dont need the `columms` since we are hardcoding this!
    wb = openpyxl.Workbook()
    active_ws: Worksheet = wb.active
    retired_devices = []
    new = []
    diff_location = []
    for obj in iterable:
        # (old_name, new_name, old_location, new_location, editdate, is_active)
        if obj[5] == 'Retired':
            retired_devices.append(obj)
        elif not obj[0]: # if it has no old name, it is a new device
            new.append(obj)
        elif obj[2] != obj[3]: # if there is a difference in location (and there was an old name [see above elif]), it is a changed asset
            if obj in new:
                # it is not necessarily the case that EVERY instance will show up here, for example, if a device is retired a few months prior
                # then, later it is redeployed
                new.remove(obj) # if we add a device, then it moves, it isn't a new device, so we remove it from the new table
            diff_location.append(obj)
    title_font = Font(name='Calibri', size=20, bold=True)
    wb = openpyxl.Workbook()
    active_ws: Worksheet = wb.active
    # write the new table
    active_ws["A1"] = "New Devices!"
    active_ws["A1"].font = title_font
    for count, iter in enumerate(new):
        active_ws[f"A{count + 3}"] = iter[1]
        active_ws[f"B{count + 3}"] = iter[3]
    if new:
        active_ws.column_dimensions["A"].width = 20
        active_ws.column_dimensions["B"].width = 20
        sty = TableStyleInfo(name="TableStyleDark8", showRowStripes=True)
        # if new exists, count will exist, dw little bro
        table = Table(displayName="exported", ref=f"A2:B{count + 3}")
        table.tableStyleInfo = sty
        active_ws.add_table(table)
        active_ws["A2"] = "Device Name"
        active_ws["B2"] = "Device Location"
    else:
        active_ws["A3"] = "There are no new devices"

    # write the moved devices
    active_ws["D1"] = "Devices that moved"
    active_ws["D1"].font = title_font
    for count, iter in enumerate(diff_location):
        active_ws[f"D{count + 3}"] = iter[1]
        active_ws[f"E{count + 3}"] = iter[2]
        active_ws[f"F{count + 3}"] = iter[3]
    if diff_location:
        for col in ["D", "E", "F"]:
            active_ws.column_dimensions[col].width = 20
        sty = TableStyleInfo(name="TableStyleDark9", showRowStripes=True)
        table = Table(displayName="moved", ref=f"D2:F{count + 3}")
        table.tableStyleInfo = sty
        active_ws.add_table(table)
        active_ws["D2"] = "Device Name"
        active_ws["E2"] = "Old Location"
        active_ws["F2"] = "New Location"
    else:
        active_ws["D3"] = "There are no moved devices"

    # write the retired devices, name and location. simple as that
    active_ws["H1"] = "Retired Devices"
    active_ws["H1"].font = title_font
    for count, iter in enumerate(retired_devices):
        active_ws[f"H{count + 3}"] = iter[1]
        active_ws[f"I{count + 3}"] = iter[3]
    if retired_devices:
        sty = TableStyleInfo(name="TableStyleDark3", showRowStripes=True)
        table = Table(displayName="retired", ref=f"H2:I{count + 3}")
        table.tableStyleInfo = sty
        active_ws.add_table(table)
        active_ws.column_dimensions["H"].width = 20
        active_ws.column_dimensions["I"].width = 20
        active_ws["H2"] = "Device name"
        active_ws["I2"] = "Device Location"
    else:
        active_ws["H3"] = "There are no retired devices"
    active_ws["L1"] = f'{month_str}\'s device overview'
    active_ws["L1"].font = title_font
    wb.save(filename)


# not really an 'export' file, but is only used here, an fits nowhere else really..
def open_explorer_at_file(self, file: str):
    # maybe have setting (only one or the other) to open the file in explorer, or to open the file..
    file = os.path.dirname(file)

    if self.settings_report_auto_open_checkbox.isChecked():
        file = os.path.realpath(file)
        os.startfile(file)


def create_backup(self):
    time_and_date = str(datetime.datetime.now()).replace(":", "-")[:19]
    filename = f"INVMAN_BACKUP__{time_and_date}"
    backup_dir = self.config["backup_path"]
    if not backup_dir.endswith("/") or not backup_dir.endswith("\\"):
        backup_dir += "/"
    filename += ".db"
    end_file = f"{backup_dir}{filename}"
    shutil.copyfile("main.db", end_file)
    self.display_message("Success!", f"Backup created successfully: {filename}")
    open_explorer_at_file(self, end_file)

def export_changed(self, csv: bool, dir, time_stamp, month, year):
    # when we export the changed table, we create multiple tables for each 'type'
    # 1. retired devices (blue table?)
    # 2. devices that have changed (orange table?)
    # 3. new devices (green-ish table?)
    csv_or_xlsx_str = ".csv" if csv is True else ".xlsx"
    data = fetch_changed_assets(self.connection, month, year)
    month_str = self.months[month -1] # i guess we're over by one lol
    special_columns = ["Old Name", "New Name", "Old Location", "New Location", "Date Changed", "Retired?"]
    file = f'{dir}CHANGED_{time_stamp}{csv_or_xlsx_str}'
    if csv:
        # we'll leave the csv output like this, but have a custom excel output
        write_iter_into_csv(special_columns, data, file)
    else:
        write_changed_into_excel(data, file, month_str)
    open_explorer_at_file(self, file)

def export_date_range(self, csv: bool, dir, time_stamp, start_date, end_date):
    csv_or_xlsx_str = ".csv" if csv is True else ".xlsx"
    data = fetch_from_date_range(self.connection, start_date, end_date)
    file = f'{dir}Date-Range_{time_stamp}{csv_or_xlsx_str}'
    if csv:
        write_iter_into_csv(export_columns, data, file)
    else:  # excel export :D
        write_iter_into_excel(export_columns, data, file)
    open_explorer_at_file(self, file)

def export_all(self, csv: bool, dir, time_stamp):
    csv_or_xlsx_str = ".csv" if csv is True else ".xlsx"
    data = fetch_all_for_backup(self.connection)
    print("example of data line:", data[0])
    columns = export_columns[:-4] + ["Retirement Date", "Notes", "Local or Clouded", "loandate", "returndate", "uniqueid"]
    file = f'{dir}ALL-ASSETS_{time_stamp}{csv_or_xlsx_str}'
    if csv:
        write_iter_into_csv(columns, data, file)
    else:  
        write_iter_into_excel(columns, data, file)
    open_explorer_at_file(self, file)

def export_extra_intune_data(self, csv, dir, time_stamp, data): # data is of 'IntuneObj' type (util\intune_import.py)
    csv_or_xlsx_str = ".csv" if csv is True else ".xlsx"
    columns = ["Name", "Serial Number", "Manufacturer", "Model", "User", "Deployment Date", "Replacementdate"]
    file = f'{dir}INTUNE_EXTRAS_{time_stamp}{csv_or_xlsx_str}'
    if csv:
        write_iter_into_csv(columns, data, file)
    else:  
        write_iter_into_excel(columns, data, file)
    open_explorer_at_file(self, file)


def compare_intune_and_invisman(self):
    intune_file = self.reports_utilities_intune_file_path.text()
    if intune_file is None:
        self.display_message("Error!", "You do not have a selected path in the 'Intune Comparison' text box")
    # this file is provided by intune
    # you can find it from the Itune admin center -> Devices -> Windows Devices -> "Export" button
    # it will create a .zip, and inside that .zip is an excel file with the data
    # much of the data is useless, but it does provided a useful amount of extra stuff
    # this is primar comparing for deficiencies (devices exists in one but not the other)
    # it also looks for mismatches in serial number and names
    # it will also do checks to ensure that column names are where they should be
    class IntuneObj:
        def __init__(self, device_name, sn, manu, model):
            self.name = device_name
            self.serial = sn
            self.manufacturer = manu
            self.model = model
        
        def __repr__(self):
            return f'{self.name} | {self.serial}'

        def __iter__(self):
            yield self.name
            yield self.serial
            yield self.manufacturer
            yield self.model
    intune_list = []
    with open(intune_file, "r") as file:
        reader = csv.reader(file)
        for count, row in enumerate(reader):
            if count == 0:
                # we do a quick check to ensure microsoft hasnt done something stupid and changed the column exports for some reason
                if row[1] != "Device name":
                    self.display_message("Intune Error", "The column name at position 'B' is not 'Device name'")
                if row[8] != "Serial number":
                    self.display_message("Intune Error", "The column name at letter 'I' is not 'Serial number'")
                if row[9] != "Manufacturer":
                    self.display_message("Intune Error", "The column name at letter 'J' is not 'Manufacturer'")
                if row[10] != "Model":
                    self.display_message("Intune Error", "The column name at letter 'K' is not 'Model'")
                continue
            intune_list.append(IntuneObj(row[1], row[8], row[9], row[10]))
    invisman_db = fetch_all(self.connection)
    in_invis_not_intune = []
    in_intune_not_invis = []
    discrepancy = []
    seen = []
    duplicate_intune_values = {} # refers to instances where the SN's are the same, this results from a wiped device not deleted from intune
    both = []
    for invent in invisman_db:
        for intune in intune_list:
            if invent.serial == intune.serial:
                both.append(invent.serial)
                if invent.name != intune.name:
                    # sometimes have discrepancies with this...
                    log.debug(f"Export, not matching. Intune name: {intune.name} . invisman name: {invent.name}")
                    discrepancy.append((invent, intune))
    for sn in invisman_db:
        if sn.serial not in both:
            in_invis_not_intune.append(sn)
    for sn in intune_list:
        if sn.serial not in both:
            in_intune_not_invis.append(sn)
    for sn in intune_list:
        if sn.serial in seen:
            if sn in duplicate_intune_values.keys():
                duplicate_intune_values[sn.serial] += 1
            else:
                duplicate_intune_values[sn.serial] = 2
        else:
            seen.append(sn.serial)
    
    export_file = self.export_file_path_choice.text()
    write_comparison_to_excel(self, export_file, in_invis_not_intune, in_intune_not_invis, discrepancy, duplicate_intune_values)

def write_comparison_to_excel(self, export_dir, invis_only, intune_only, discrepancy, dup_intune):
    # honestly, writing this into csv seems sort of trivial and not very useful
    # well, not trivial because it's hard, but trivial because there is no great spot for the radio button..
    # also how would you represent the 3 different types in a csv file?
    # in invisman, not intune. in intune, not invisman, discrepancies in naming
    full_file_path = f'{export_dir}/intune-comparison-{str(datetime.datetime.now()).replace(":", "-")[:19]}.xlsx'
    # does "export_dir" already have a slash at the end???
    workb = openpyxl.Workbook()
    ws: Worksheet = workb.active
    ws["A1"] = "Exists in invisman ✅ Exists in intune ❌"
    ws["A2"] = "Name"
    ws["B2"] = "Serial"
    ws["C2"] = "Manufacturer"
    ws["D2"] = "Model"
    ws.column_dimensions["A"].width = 30
    ws.column_dimensions["B"].width = 30
    ws.column_dimensions["C"].width = 30
    ws.column_dimensions["D"].width = 30
    ws.column_dimensions["E"].width = 30
    ws.column_dimensions["F"].width = 30
    ws.column_dimensions["G"].width = 30
    ws.column_dimensions["H"].width = 30
    for count, invis_obj in enumerate(invis_only):
        ws[f'A{count +3}'] = invis_obj.name
        ws[f'B{count +3}'] = invis_obj.serial
        ws[f'C{count +3}'] = invis_obj.manufacturer
        ws[f'D{count +3}'] = invis_obj.model
    sty = TableStyleInfo(name="TableStyleDark1", showRowStripes=True, showFirstColumn=False, showLastColumn=False, showColumnStripes=False)
    table = Table(displayName="Exported", ref=f'A2:D{count+3}')
    table.tableStyleInfo = sty
    ws.add_table(table)
    start_second_table = f'A{count +5}'
    ws[f"A{count+ 4}"] = "Exists in intune ✅ Exists in invisman ❌"
    ws[f"A{count+ 5}"] = "Name"
    ws[f"B{count+ 5}"] = "Serial"
    ws[f"C{count+ 5}"] = "Manufacturer"
    ws[f"D{count+ 5}"] = "Model"
    
    for second_count, intune_obj in enumerate(intune_only):
        # +6 because index starts at 1 (+3) and the +3 from the stuff above ^^ and +2 from the titles for this row
        ws[f'A{count + second_count +6}'] = intune_obj.name
        ws[f'B{count + second_count +6}'] = intune_obj.serial
        ws[f'C{count + second_count +6}'] = intune_obj.manufacturer
        ws[f'D{count + second_count +6}'] = intune_obj.model

    sty = TableStyleInfo(name="TableStyleDark3", showRowStripes=True, showFirstColumn=False, showLastColumn=False, showColumnStripes=False)
    table_2 = Table(displayName="da_second", ref=f'{start_second_table}:D{second_count + count +6}')
    table_2.tableStyleInfo = sty
    ws.add_table(table_2)
    third_table_begin = f'A{count + second_count + 8}'
    ws[f'A{count + second_count + 7}'] = "Data Mismatch❌❌"
    ws[f"A{count + second_count + 8}"] = "Name (intune)"
    ws[f"B{count + second_count + 8}"] = "Serial"
    ws[f"C{count + second_count + 8}"] = "Manufacturer"
    ws[f"D{count + second_count + 8}"] = "Model"
    ws[f"E{count + second_count + 8}"] = "Name (INVISMAN)"
    ws[f"F{count + second_count + 8}"] = "Serial (Matching)"
    ws[f"G{count + second_count + 8}"] = "Manufacturer (May match)"
    ws[f"H{count + second_count + 8}"] = "Model (Should Match)"
    for third_count, (intune_obj, invis_obj) in enumerate(discrepancy):
        ws[f'A{count + second_count + third_count +9}'] = intune_obj.name
        ws[f'B{count + second_count + third_count +9}'] = intune_obj.serial
        ws[f'C{count + second_count + third_count +9}'] = intune_obj.manufacturer
        ws[f'D{count + second_count + third_count +9}'] = intune_obj.model
        ws[f'E{count + second_count + third_count +9}'] = invis_obj.name
        ws[f'F{count + second_count + third_count +9}'] = invis_obj.serial
        ws[f'G{count + second_count + third_count +9}'] = invis_obj.manufacturer
        ws[f'H{count + second_count + third_count +9}'] = invis_obj.model
    
    sty = TableStyleInfo(name="TableStyleDark5", showRowStripes=True, showFirstColumn=False, showLastColumn=False, showColumnStripes=False)
    table_3 = Table(displayName="da_third", ref=f'{third_table_begin}:H{third_count + second_count + count +9}')
    table_3.tableStyleInfo = sty
    ws.add_table(table_3)
    fouth_table_begin = f'A{count + second_count + third_count + 12}' # is this right!?!?
    ws[f'A{count + second_count + third_count + 12}'] = "Duplicate S/N (intune)❌"
    ws[f"B{count + second_count + third_count + 12}"] = "Occurances"
    for final_count, (sn, amount) in enumerate(dup_intune.items()):
        ws[f'A{count + second_count + third_count +final_count + 13}'] = sn
        ws[f'B{count + second_count + third_count +final_count + 13}'] = amount
    sty = TableStyleInfo(name="TableStyleDark2", showRowStripes=True, showColumnStripes=False)
    table_4 = Table(displayName="final", ref=f'{fouth_table_begin}:B{count + second_count + third_count + final_count + 13}')
    table_4.tableStyleInfo = sty
    ws.add_table(table_4)
    try:
        workb.save(full_file_path)
    except PermissionError:
    # complain here...
        self.display_message("Error!", f"permission writing to file path: {full_file_path}\nConsider changing your report folder to something else")
    open_explorer_at_file(self, full_file_path)
    

def compare_ip_to_site_and_invisman(self):
    # so we will filter columns that don't have the "Endpoint Name" or "IP" column, we only want those ones...
    pass

def export_by_return_date(self, csv: bool, dir, time_stamp, date_start, date_end):
    csv_or_xlsx_str = ".csv" if csv is True else ".xlsx"
    file = f"{dir}by_return_date_range{time_stamp}{csv_or_xlsx_str}"
    data = fetch_by_loaned_date(self.connection, date_start, date_end)
    if csv:
        write_iter_into_csv(export_columns, data, file)
    else:  # excel export :D
        write_iter_into_excel(export_columns, data, file)
    open_explorer_at_file(self, file)

def export_all_return_date(self, csv: bool, dir, time_stamp):
    csv_or_xlsx_str = ".csv" if csv is True else ".xlsx"
    file = f"{dir}by_return_date{time_stamp}{csv_or_xlsx_str}"
    data = fetch_all_loaned(self.connection)
    if csv:
        write_iter_into_csv(export_columns, data, file)
    else:  # excel export :D
        write_iter_into_excel(export_columns, data, file)
    open_explorer_at_file(self, file)
    
