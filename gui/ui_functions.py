import psycopg2
from gui.auto import Ui_MainWindow
from PyQt5.QtWidgets import (
    QApplication,
    QMainWindow,
    QTableWidgetItem,
    QPushButton,
    QMessageBox,
    QMenu,
    QCheckBox,
    QFileDialog,
    QCalendarWidget
)
from PyQt5.QtCore import QDate, Qt, QDate, QFile, QTextStream, QRect, pyqtSignal, QThread
from PyQt5.QtGui import QCursor, QPainter, QColor, QTextCharFormat
from util.data_types import InventoryObject, TableObject, create_inventory_object
from util.db_util import patch_dates
from util.export import export_active, export_changed, export_retired, export_loc, export_replacementdate, export_date_range, export_by_return_date, export_all_return_date
from db.fetch import (fetch_all, fetch_all_enabled_for_table, fetch_from_uuid_to_update, fetch_all_for_table, fetch_all_serial, fetch_by_serial,
    fetch_all_extras, fetch_from_date_range, fetch_all_for_backup, fetch_all_name, fetch_by_year)
from db.insert import new_entry
from db.update import increase_extra_by_one, update_full_obj, delete_from_uuid, retire_from_uuid, unretire_from_uuid, decrease_extra_by_one, increase_extra_by_one
from db.backup import BackupThread, backup_invisman
from gui.notes_window import NotesWindow
from gui.bulk_insert_window import BulkWindow
from gui.export_graph_window import ExportGraph
from gui.settings import dark_light_mode_switch, set_dark, set_light
from util.export import create_backup, compare_intune_and_invisman, compare_ip_to_site_and_invisman, export_all
from volatile.write_to_volatile import write_to_config, read_from_config
from data.visualization import DataCanvas
from types import MethodType
from gui.insert_functions import (
    fetch_categories_and_years,
    force_json_sync,
    update_replacement_date,
    refresh_asset_types,
    add_asset_type,
    refresh_asset_categories,
    fetch_all_asset_types,
    refresh_asset_location,
    refresh_manufacturer
)
from gui.add_item_window import GenericAddJsonWindow
from gui.new_extra_window import ExtraWindow
from util.intune_import import import_intune
from datetime import datetime
from psycopg2 import connect
from sshtunnel import SSHTunnelForwarder, BaseSSHTunnelForwarderError
from gui.thread import PostgresListen
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT
from keyring import get_credential
from gui.overrides import InvisManItem
import re
import pyperclip # for copying text to the clipboard (right click on row -> copy S/N)
import logging
logging.basicConfig(filename="invisman.log", format="%(asctime)s %(levelname)s: %(message)s", filemode="w")
log = logging.getLogger("ui_functions")
class MainProgram(QMainWindow, Ui_MainWindow):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setupUi(self)
        self.config = read_from_config()
        self.imported_methods()  # call the imported methods into scope of the class
        # we must check config to see if there are (at all!!) settings for the invisman server and stuff
        # because someone booting for the first time wont have the configurations configured..
        # we also have to do checks for where self.connection is used, so it doesn't goof everything if the person doesn't
        # have anything configured yet
        try:
            self.connection = self.create_db_connection(self.config["invisman_ip"])
        except ValueError as e:
            log.warning("Missing values, likely a config problem: ", e)
            self.connection = None
        # patch_dates(self.connection, self.fetch_categories_and_years()) # was a o
        self.active_notes_window = None
        self.active_json_window = None
        self.active_export_graph_window = None
        self.new_extra_window = None
        self.new_bulk_window = None
        self.insert_active_uuid = ""  # this is our variable for knowing if we are
        # editing an entry, or adding a new one. depends if it is empty string, or uuid4
        self.today = QDate.currentDate() # try to save on calling this a thousand times lol
        self.calendar_data = {} # this holds the data gathered from self.handle_and_refresh_analytics_calendars for one given year
        self.default_columns = [
            "Asset Type",
            "Manufacturer",
            "Serial Number",
            "Model",
            "Cost",
            "Assigned To",
            "Device Name",
            "Asset Location",
            "Asset Category",
            "Deployment Date",
            "Replacement Date",
            # retirement date would go here...
            "Notes",
            "Clouded or Local",
            "Date Loaned",
            "Date to Return"
        ]
        # thanks AI
        self.months = [
            "January", "February", "March", "April",
            "May", "June", "July", "August",
            "September", "October", "November", "December"
        ]        # self.setStyle(QStyleFactory.create("Fusion"))
        # there is some argument to use a QTableView instead of a QTableWidget, since the view better supports
        # M/V style programming, which would (in theory) significantly improve the performance of certain
        # operations, namely filtering. would require quite a lot of refactoring though. so maybe another time :)
        # https://stackoverflow.com/questions/6785481/how-to-implement-a-filter-option-in-qtablewidget
        # the concept is that QTableWidget has a built-in model, and a QTableView does not, so you can edit it
        # ui functions
        self.calendarWidget.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader)
        self.filter_user_text.returnPressed.connect(self.handle_filter_request)
        if self.connection: # this is when the connection is made successfully!
            self.force_json_sync(self.connection)
            self.connection.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
            self.refresh_table()
            # self.populate_table_with(fetch_all_enabled_for_table(self.connection), False)
            self.populate_extra_table()
            self.reports_export_location_combobox.addItems(self.refresh_asset_location(self.connection))
            # only run if connection is successful!
            if self.config["opt_in_backup"]:
                thr = BackupThread(self.config["backup_path"], self.connection, self.config["last_daily_backup"], self.config["last_weekly_backup"], self.config["last_monthly_backup"])
                # thr.run = lambda:)
                thr.send_res.connect(self.handle_backup_callback)
                thr.start()
        # initialize the buttons for the calendar
        for count, button in enumerate([self.analytics_month_button_jan, self.analytics_month_button_feb, self.analytics_month_button_mar, self.analytics_month_button_apr, self.analytics_month_button_may,
                        self.analytics_month_button_jun, self.analytics_month_button_jul, self.analytics_month_button_aug, self.analytics_month_button_sep, self.analytics_month_button_oct,
                        self.analytics_month_button_nov, self.analytics_month_button_dec]):
            # funny little *_ to ignore the pyqt5 boolean being passed through
            button.clicked.connect(lambda *_, x=count: self.update_calendar_from_selected_month(x + 1)) 
        self.ham_button_insert.clicked.connect(lambda: self.swap_to_window(1))
        self.ham_button_view.clicked.connect(lambda: self.swap_to_window(0))
        self.ham_button_analytics.clicked.connect(lambda: self.swap_to_window(2))
        self.ham_button_reports.clicked.connect(self.swap_reports_refresh)
        self.ham_button_settings.clicked.connect(lambda: self.swap_to_window(4))
        self.ham_button_extra.clicked.connect(lambda: self.swap_to_window(5))
        self.insert_asset_category_combobox.currentIndexChanged.connect(
            self.update_replacement_date
        )
        self.insert_conditional_retirement_date_fmt.setDate(self.today)
        self.insert_date_loaned_date.setDate(self.today)
        self.insert_date_returned_date.setDate(self.today) # just today i guess?
        self.insert_insert_button.clicked.connect(self.check_data_and_insert)
        self.insert_clear_selections_button.clicked.connect(
            self.set_insert_data_to_default
        )
        self.refresh_table_button.clicked.connect(self.handle_filter_request)
        self.main_table.setSortingEnabled(True) # YOU!! this causes the weird inconsistencies..
        # removed since i think it is a bit of over-engineering
        # self.view_columns_button.clicked.connect(self.view_button_reveal_checkboxes)
        self.checkbox_view_retired_assets.clicked.connect(self.refresh_table)
        self.settings_update_button.clicked.connect(self.write_config)
        self.filter_column_button.clicked.connect(self.handle_filter_request)
        self.filter_options_combobox.addItem("Global")
        self.filter_options_combobox.addItems(self.default_columns)
        self.reports_export_file_combobox.addItems(["Excel", "CSV"])
        self.insert_deployment_date_fmt.setDisplayFormat(
            "yyyy-MM-dd"
        )  # thanks qt5 for randomly changing the default display format... commi #108
        self.reports_export_by_date_from.setDate(self.today)
        self.reports_export_by_date_until.setDate(self.today)
        self.export_export_loaned_range_start_date.setDate(self.today)
        self.export_export_loaned_range_end_date.setDate(self.today)
        self.export_file_dialog_button.clicked.connect(self.open_report_file_dialog)
        self.settings_file_dialog_button.clicked.connect(self.open_settings_file_dialog)
        self.insert_replacement_date_fmt.setDisplayFormat("yyyy-MM-dd")
        self.insert_conditional_retirement_date_fmt.setDisplayFormat("yyyy-MM-dd")
        self.reports_utilities_intune_run_button.clicked.connect(self.compare_intune_and_invisman)
        self.reports_utilities_compare_intune_file_dialog.clicked.connect(self.intune_filedialog)
        self.reports_utilities_import_intune_dialog.clicked.connect(self.intune_import_filedialog)
        self.insert_name_text.textChanged.connect(self.name_input_typed)
        # when date is changed, update the replacement date accordingly
        self.insert_deployment_date_fmt.dateChanged.connect(self.update_replacement_date)
        self.analytics_export_top_button.clicked.connect(
            lambda: self.export_graph(True)
        )
        # allow us to reach settings
        self.settings_darkmode_checkbox.clicked.connect(
            lambda: dark_light_mode_switch(
                self, self.settings_darkmode_checkbox.isChecked()
            )
        )
        self.insert_open_bulk_insert_window.clicked.connect(self.display_bulk_insert_window)
        self.settings_switch_to_main_on_insert_checkbox.setChecked(self.config["switch_view_on_insert"])
        if self.config["dark_mode"] is True:
            self.settings_darkmode_checkbox.setChecked(True)
            set_dark(self)
        else:
            set_light(self)
        if self.config["opt_in_backup"]:
            self.settings_enable_backups_checkbox.setChecked(True)
        if self.config["auto_open_report_on_create"] is True:
            self.settings_report_auto_open_checkbox.setChecked(True)
        # populate the bulk profiles from config
        self.settings_backup_dir_text.setText(self.config["backup_path"])
        self.settings_ip_text.setText(self.config["invisman_ip"])
        # opens with height == 250, so no need to `else` set that..
        self.insert_widgets = [
            self.checkbox_assettype,
            self.checkbox_manufacturer,
            self.checkbox_serial,
            self.checkbox_model,
            self.checkbox_cost,
            self.checkbox_assignedto,
            self.checkbox_name,
            self.checkbox_assetlocation,
            self.checkbox_assetcategory,
            self.checkbox_deploymentdate,
            self.checkbox_replacementdate,
            self.checkbox_notes,
            self.checkbox_is_local,
            self.checkbox_date_loaned,
            self.checkbox_date_to_return
             ]
        # enabled by default, we will set the width to 0 :)
        self.insert_conditional_status_frame.setFixedWidth(0)
        self.insert_conditional_loan_frame.setFixedWidth(0)
        self.insert_status_bool.activated.connect(self.hide_or_show_insert_conditional)
        self.insert_is_loaned_out_checkbox.stateChanged.connect(self.hide_or_show_loan_conditional)
        for count, checkbox in enumerate(self.insert_widgets):
            self.handle_checkboxes_and_columns(count, checkbox)
        # populating combo boxes. "" is an empty default value
        self.categories, self.asset_types, self.locations, self.manufacturers = self.fetch_all_asset_types()
        self.insert_asset_category_combobox.addItem("")
        self.insert_asset_type_combobox.addItem("")
        self.insert_asset_location_combobox.addItem("")
        self.insert_manufacturer_combobox.addItem("")
        self.insert_asset_category_combobox.addItems(self.categories)
        self.insert_asset_type_combobox.addItems(self.asset_types)
        self.insert_asset_location_combobox.addItems(self.locations)
        self.insert_manufacturer_combobox.addItems(self.manufacturers)
        self.extra_add_new_button.clicked.connect(self.display_extra_window)
        # true = retired, false = in use
        self.insert_status_bool.addItems(["Active", "Retired"])
        # thr possible? might be quicker to load "non-visible by defualt" content on sep thread
        # should we get the current date...? more effecticnt?
        self.insert_deployment_date_fmt.setDate(self.today)
        self.insert_replacement_date_fmt.setDate(self.today)
        self.insert_cost_spinbox.setMaximum(99999.99)
        # leave the insert_replacement_date_fmt for when the user selects the hardware type
        self.insert_asset_category_add_option.clicked.connect(
            lambda: self.display_generic_json("Category")
        )
        self.insert_asset_type_add_option.clicked.connect(
            lambda: self.display_generic_json("Type")
        )
        self.insert_asset_location_add_option.clicked.connect(
            lambda: self.display_generic_json("Location")
        )
        self.insert_manufacturer_add_option.clicked.connect(
            lambda: self.display_generic_json("Manufacturer")
        )
        self.filter_clear_button.clicked.connect(self.clear_filter)
        self.export_file_path_choice.setText(self.config["default_report_path"])
        self.reports_export_main_export_button.clicked.connect(
            self.interface_handle_export
        )
        self.reports_utilities_import_intune_button.clicked.connect(self.intune_import)
        # default values for the "exported changed" (pulls from the `changed` table)
        self.reports_export_export_changed_combo.addItems(self.months)
        # this feels sloppy... i feel like we should just get the date once when init the program...
        self.reports_export_export_changed_combo.setCurrentIndex(datetime.today().month -1) # am i stupid or is it not possible to view december??
        self.report_export_export_changed_spinbox.setMaximum(3000) # this just in, unexpected behaviour will occur in the year 3001
        self.report_export_export_changed_spinbox.setValue(datetime.today().year)
        # edit buttons
        self.set_table_size_and_headers(self.default_columns)
        self.main_table.setContextMenuPolicy(Qt.CustomContextMenu)  # error for no reason..?
        self.main_table.customContextMenuRequested.connect(
            self.display_table_context_menu
        )
        self.set_extra_headers()
        self.extra_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.extra_table.customContextMenuRequested.connect(
            self.display_extra_table_context_menu
        )
        # these are my wonderful hand-choosen sizes for the extra table columns :)
        self.extra_table.setColumnWidth(0, 225)
        self.extra_table.setColumnWidth(2, 50)
        self.extra_table.setColumnWidth(3, 50)
        self.extra_table.setColumnWidth(4, 50)
        self.extra_table.setColumnWidth(5, 130)
        self.extra_table.setColumnWidth(6, 300)
        # threaded analyitics spawning :)
        self.graphs_and_charts_top = ["Line", "Bar"]
        self.acceptable_all_charts = [
            "Manufacturer",
            "Asset Category",
            "Asset Type",
            "Asset Location",
            "Deployment Date",
            "Replacement Date",
        ]
        self.acceptable_pie_charts = self.acceptable_all_charts.copy()
        self.acceptable_pie_charts.append("Notes")
        self.analytics_field_combobox_top.addItems(self.graphs_and_charts_top)
        self.analytics_field_combobox_bottom.addItems(self.acceptable_pie_charts)
        self.graph_1 = DataCanvas(
            conn=self.connection,
            parent=self.analytics_graph_top,
            width=10,
            height=4,
            dpi=100,
            height_2=290,
            width_2=790,
        )
        # self.graph_2.figure.subplots_adjust(left=-0.1)  # was used to move the pie chart. Fine where is
        self.analytics_field_combobox_top.currentIndexChanged.connect(
            lambda: self.graph_1.change_graph(
                self.analytics_field_combobox_bottom.currentText(),
                self.analytics_field_combobox_top.currentText(),
            )
        )
        self.analytics_field_combobox_bottom.currentIndexChanged.connect(
            lambda: self.graph_1.change_graph(
                self.analytics_field_combobox_bottom.currentText(),
                self.analytics_field_combobox_top.currentText(),
            )
        )
        self.analytics_year_positive.clicked.connect(lambda: self.handle_and_refresh_analytics_calendars(False))
        self.analytics_year_negative.clicked.connect(lambda: self.handle_and_refresh_analytics_calendars(True))
        self.analytics_year_input.setText(str(self.today.year()))
        self.analytics_year_input.textChanged.connect(self.handle_analytics_text_change)
        self.calendarWidget.clicked[QDate].connect(self.on_calendar_click)
        # configure the serial input to update the button next to it
        self.insert_serial_text.textChanged.connect(self.serial_input_typed)
        self.insert_model_text.textChanged.connect(self.model_input_typed)
        # set the button as disabled because it does not match a serial number
        # see self.serial_input_typed for more
        self.insert_serial_is_unique_button.setEnabled(False)
        self.insert_serial_is_unique_button.clicked.connect(self.pull_unique_uuid_data)
        # should be threaded?: edit: doesnt seem too bad on performance somehow...
        # okay, so if the connection isn't initialized, we can ignore this part
        # since the data doesn't matter, and the thread wont matter either
        # the user can use the "Test Connection"
        if self.connection:
            self.graph_1.change_graph(
                self.config["top_graph_data"], self.config["top_graph_type"]
            )
            self.analytics_field_combobox_top.setCurrentText(self.config["top_graph_data"])
            self.handle_and_refresh_analytics_calendars()
            self.settings_update_button.clicked.connect(self.write_config_tell_user)

            # postgres thread...
            self.postgres_listen_thread = PostgresListen(self.connection)
            self.postgres_listen_thread.start()
            self.postgres_listen_thread.notifier.connect(self.force_sync)

    # overwritten methods

    def closeEvent(self, a0):
        self.write_config()
        if self.connection:
            # in the first-startup case where the user hasn't set the ip correctly
            self.connection.close() # close connection after we exit app..
        a0.accept()  # another random complaint from pyright

    def copy_text(self, sn):
        pyperclip.copy(sn)

    def add_asset_to_flagged(self, uniqueid):
        # why not hold it in config here?
        log.debug(f"adding {uniqueid} to flagged assets")
        self.config["flagged_assets"][uniqueid] = str(datetime.today())
        self.refresh_table()

    def remove_asset_from_flagged(self, uniqueid):
        self.config["flagged_assets"].pop(uniqueid)
        self.refresh_table()

    # regular methods
    def imported_methods(self):
        # for loop at some point? lmao
        self.update_replacement_date = MethodType(update_replacement_date, self)
        self.refresh_asset_types = MethodType(refresh_asset_types, self)
        self.refresh_asset_category = MethodType(refresh_asset_categories, self)
        self.refresh_asset_location = MethodType(refresh_asset_location, self)
        self.refresh_manufacturer = MethodType(refresh_manufacturer, self)
        self.fetch_all_asset_types = MethodType(fetch_all_asset_types, self)
        self.force_json_sync = MethodType(force_json_sync, self)
        self.fetch_categories_and_years = MethodType(fetch_categories_and_years, self)
        self.compare_intune_and_invisman = MethodType(compare_intune_and_invisman, self)

    def display_message(self, title: str, information: str):
        msg = QMessageBox()
        msg.setText(information)
        msg.setWindowTitle(title)
        msg.exec_()

    def display_table_context_menu(self, position=None):
        menu = QMenu()
        # we need to determine if the select row is retired or normal
        index = self.main_table.indexAt(position)
        row = index.row()
        # our_uuid = self.main_table.item(row, 15).text()
        our_uuid = self.main_table.item(row, 15).text()
        # so we can add the correct button (retire / unretire) and the correct slot
        # item will be none if the retirment date row is not shown
        # NEW items need to also update this number below here so the retire / unretire works as expected
        retirement_option = self.main_table.item(row, 15)
        menu.addAction(
            "Update",
            lambda: self.try_update_row(
                position
            ),
        )
        maybe_name = self.main_table.item(row, 1)
        if maybe_name:
            if  maybe_name.background().color().name() == "#ff0000":
                menu.addAction("Unflag device", lambda: self.remove_asset_from_flagged(our_uuid))
            else:
                menu.addAction("Flag device", lambda: self.add_asset_to_flagged(our_uuid))
        menu.addAction("Copy SN", lambda: self.copy_text(self.main_table.item(row, 2).text()))
        menu.addAction("Copy Name", lambda: self.copy_text(self.main_table.item(row, 6).text()))
        if retirement_option:
            if retirement_option.text() != "":
                # option when retired assets are visible, but we click on a non-retired asset
                menu.addAction(
                    "Retire",
                    lambda: self.try_retire_row(our_uuid),
                )
        else:
            menu.addAction(
                "Retire",
                lambda: self.try_retire_row(our_uuid),
            )
        menu.exec_(QCursor.pos())

    def display_extra_table_context_menu(self, position=None):
        menu = QMenu()
        index = self.extra_table.indexAt(position)
        row = index.row()
        for x in range(10):
            y = self.extra_table.item(row, x)
        menu.addAction("Edit", lambda: self.display_extra_window(self.extra_table.item(row, 7).text()))
        menu.exec_(QCursor.pos())

    def delete_and_remove_row(self, row):
        id = self.main_table.item(row, 14).text()
        delete_from_uuid(self.connection, id)
        self.main_table.removeRow(row)

    def view_button_reveal_checkboxes(self):
        if self.view_toggle_frame.width() == 800:
            self.view_toggle_frame.setFixedWidth(80)
        else:
            self.view_toggle_frame.setFixedWidth(800)

    def handle_checkboxes_and_columns(
        self, column: int, box: QCheckBox
    ):  # creates the buttons for the checkboxes for disabling columns
        # box.clicked.connect(lambda: self.main_table.setColumnHidden(column, not box.isChecked))

        def button_target():  # silly nested method doesn't want to be a lambda...
            self.main_table.setColumnHidden(column, not box.isChecked())

        # if you replace this function and col with lambda, it does not work. on god
        box.clicked.connect(button_target)
        try:
            if self.config["checkboxes"][self.default_columns[column]] is True:
                box.setChecked(True)
            else:
                self.main_table.setColumnHidden(column, True)
                pass  # set setchecked false by default on startup?
        except KeyError:
            box.setChecked(True)

    def open_report_file_dialog(
        self,
    ):  # when selecting the directory to store backups, it calls this
        filedialog = QFileDialog(self)
        filedialog.setFileMode(QFileDialog.FileMode.DirectoryOnly)
        path = filedialog.getExistingDirectory(self)
        if path is not None and path != "":
            self.export_file_path_choice.setText(path)

    def open_settings_file_dialog(self):
        filedialog = QFileDialog(self)
        filedialog.setFileMode(QFileDialog.FileMode.DirectoryOnly)
        path = filedialog.getExistingDirectory(self)
        if path is not None and path != "":
            self.settings_backup_dir_text.setText(path)
            
    def open_settings_ssh_file_dialog(self):
        filedialog = QFileDialog(self)
        path = filedialog.getOpenFileName(self)
        if path is not None and path != "":
            try:
                self.settings_ssh_file_text.setText(path[0])
            except TypeError: # when the user exits out of the menu...
                log.debug("type error lol", path) 
                pass

    def refresh_asset_value(
        self,
    ):  # refresh the asset value, called on startup, and when new obj is made
        # i dont see a scenario where the db would have different data than self.main_table
        # with a whole lot of rows this might be slower than db query...
        total = 0
        for row_count in range(self.main_table.rowCount()):
            for column_count in range(self.main_table.columnCount()):
                if column_count == 4:
                    item = self.main_table.item(row_count, column_count)
                    if (
                        item is not None
                    ):  # no reason to check for non int/float, since input is sanitized
                        total += float(item.text())
        # add commas between numbers...
        # we removed this for now...
        # self.reports_asset_integer_label.setText(f"{total:,.2f}")
    def change_button_color(self, button, r, g, b):
        # more abstract functions for changing button colors to be different shades of red. used for the calendar buttons and the month buttons
        button.setStyleSheet(f"""
        QPushButton {{
            background-color: rgb({r}, {g}, {b});
        }}
        QPushButton:hover {{
            background-color: rgb({min(r+30, 255)}, {min(g+30, 255)}, {min(b+30, 255)});
        }}
        QPushButton:pressed {{
            background-color: rgb({max(r-30, 0)}, {max(g-30, 0)}, {max(b-30, 0)});
        }}
        """)

    def update_month_colors(self):
        # update the month colors based on the dictionary passed in (gotten from self.handle_and_refresh_analytics_calendars)
        is_darkmode = self.settings_darkmode_checkbox.isChecked()
        month_to_button_mapping = {
        1: self.analytics_month_button_jan,
        2: self.analytics_month_button_feb,
        3: self.analytics_month_button_mar,
        4: self.analytics_month_button_apr,
        5: self.analytics_month_button_may,
        6: self.analytics_month_button_jun,
        7: self.analytics_month_button_jul,
        8: self.analytics_month_button_aug,
        9: self.analytics_month_button_sep,
        10: self.analytics_month_button_oct,
        11: self.analytics_month_button_nov,
        12: self.analytics_month_button_dec
        }
        for potential_month, button in month_to_button_mapping.items():
            if potential_month not in self.calendar_data.keys():
                if is_darkmode:
                    self.change_button_color(button, 15, 15, 15)
                else:
                    self.change_button_color(button, 255, 255, 255)
            else:
                dates = self.calendar_data[potential_month]
                if is_darkmode:
                    red_val = len(dates) * 3
                    r,g,b = min(25 + red_val, 255), max(25 - red_val, 0), max(25 - red_val, 0)
                else: # light mode
                    red_val = len(dates) * 3
                    log.debug("handling light mode??", red_val)
                    r,g,b = 255, 255 - red_val, 255 - red_val
                self.change_button_color(button, r, g, b)
                    
        
    def handle_and_refresh_analytics_calendars(self, reduce_year=None):
        # reduce_year is a bool, none or a specific year
        # true = reduce the visible year by 1
        # false = increase it by 1
        # none = keep it the same
        # when a new year is presented, we call the database to pull just: uuid, replacement_date where year in selected year
        if reduce_year is None:
            year = int(self.analytics_year_input.text())
        elif reduce_year is False:
            year = int(self.analytics_year_input.text()) + 1
        elif reduce_year is True:
            year = int(self.analytics_year_input.text()) - 1
        elif isinstance(reduce_year, int):
            year = reduce_year
        else:
            raise ValueError(f"HOW DID WE GET HERE? reduce_year should be one of the above values(none, bool, or specific year [eg. 2025]). found {reduce_year, type(reduce_year)} instead")
        self.analytics_year_input.setText(str(year))
        self.calendar_data = fetch_by_year(self.connection, year) # remember, this returns a dict!
        # default month should be present month because the default date is present date!! 
        # we should be calling self.update_calendar_colors_from_db
        self.update_month_colors()
            
    def handle_analytics_text_change(self, new_text):
        # this is called anytime the self.analyitcs_year_input changes, it will try to filter for actual years (2000-2100) and will only do something when
        # the string inside matches that
        try:
            x = int(new_text)
        except ValueError:
            return
        if x > 2000 and x < 2100:
            self.handle_and_refresh_analytics_calendars(x)
    
    def update_calendar_from_selected_month(self, month_num: int):
        # month_num is 1:12
        try:
            dates_in_month = self.calendar_data[month_num]
        except KeyError:
        # if there is nothing in that month...
            return
        try:
            year_try = int(self.analytics_year_input.text())
        except ValueError:
            self.display_message("Error!", f"The year analytic's year is not valid: {self.analytics_year_input.text()}")
            return
        self.calendarWidget.setCurrentPage(year_try, month_num)
        dark = self.settings_darkmode_checkbox.isChecked()
        increment = 35 if dark else -35
        mapping = {}
        # different colors for dark vs light mode..
        default_color = (70, 0, 0) if dark else (255, 200, 200)
        for date in dates_in_month:
            date = QDate.fromString(str(date), "yyyy-MM-dd") # turn datetime.date into string
            # i think that if a max color falls on a weekend, it will be hard to read...
            # TODO unnecessary type cast? probs a better functions to use from QDate
            if date not in mapping.keys():
                mapping[date] = QColor(*default_color)
            else:
                if dark:
                    if mapping[date].red() > 220:
                        continue
                    mapping[date].setRed(
                        mapping[date].red() + increment
                    )  # no check for max?
                else:
                    if mapping[date].green() < 45:
                        continue
                    mapping[date].setGreen(
                        mapping[date].green() + increment
                    )  # no check for max?
                    mapping[date].setBlue(mapping[date].blue() + increment)
        for date, color in mapping.items():
            cell = QTextCharFormat()
            cell.setBackground(color)
            self.calendarWidget.setDateTextFormat(date, cell)

    def on_calendar_click(self, date: QDate):
        # hide table by the date string, and swap to main view
        color = self.calendarWidget.dateTextFormat(date).background().color().getHsv()
        if not color == (-1, 0, 0, 255):
            self.clear_filter()
            self.filter_certain_column(
                date.toString("yyyy-MM-dd"),
                self.default_columns.index("Replacement Date"),
            )  # 7 should be replacment..
            self.swap_to_window(0)  # should only swap if it is valid...
            self.filter_options_combobox.setCurrentIndex(10)
        # can you tell if it is valid without iteration? color!

    def update_analytics_top_graph(self):
        # self.graph_1.axes.cla()  # clear the graph
        # self.graph_1.axes.autoscale()
        # holy hell this is torture. these stupid graphs are sooo finicky and hard to control
        # like can u not just read my mind !?
        try:
            x_axis = list(map(int, self.analytics_x_axis_text.text().split(",")))
            self.graph_1.axes.set_xticks(x_axis)
            self.graph_1.axes.set_xticklabels(x_axis)
        except ValueError:
            x_axis = self.analytics_x_axis_text.text()
            if x_axis != "":
                self.graph_1.axes.set_xticks([])
                self.graph_1.axes.set_xlabel(x_axis)
        try:
            y_axis = list(map(int, self.analytics_y_axis_text.text().split(",")))
            self.graph_1.axes.set_yticks(y_axis)
            self.graph_1.axes.set_yticklabels(y_axis)
        except ValueError:
            y_axis = self.analytics_y_axis_text.text()
            if y_axis != "":
                self.graph_1.axes.set_yticks([])
                self.graph_1.axes.set_yticklabels(y_axis)

        data = self.graph_1.fetch_from_db_and_insert(
            self.analytics_field_combobox_top.currentText()
        )
        # self.graph_1.axes.set_title(self.analytics_field_combobox_top.currentText())
        if self.analytics_field_combobox_top_2.currentText() == "Line":
            self.graph_1.axes.plot(data.values())  # plot the
            names = list(data.keys())
            for count, val in enumerate(data.values()):
                self.graph_1.axes.text(count, val, names[count])
            self.graph_1.draw()

        else:  # bar graph
            # data.values = frequency
            # data.keys = name
            self.graph_1.axes.bar(
                data.keys(), data.values(), color="maroon", width=0.2, align="edge"
            )
            names = list(data.keys())
            self.graph_1.draw()

    def swap_reports_refresh(self):
        self.stackedWidget.setCurrentIndex(3)
        self.refresh_asset_value()

    def hide_or_show_insert_conditional(self):
        if self.insert_status_bool.currentIndex() == 0:  # its active...
            self.insert_conditional_status_frame.setFixedWidth(0)
        else:
            self.insert_conditional_status_frame.setFixedWidth(240)

    def hide_or_show_loan_conditional(self):
        if self.insert_is_loaned_out_checkbox.isChecked():
            self.insert_conditional_loan_frame.setFixedWidth(240)
        else:
            self.insert_conditional_loan_frame.setFixedWidth(0)
            

    def intune_import(self):
        csv_val = (
            True if self.reports_export_file_combobox.currentText() == "CSV" else False
        )
        # ensure there is a / at the end :)
        select_directory = self.export_file_path_choice.text()
        select_directory = select_directory if select_directory.endswith("/") is True else f"{select_directory}/"
        time_stamp = str(datetime.now()).replace(":", "-")[:19]  # should always end in a /, need to validate elsewhere
        intune_user_file = self.reports_utilities_import_intune_text.text()
        import_intune(self, intune_user_file, select_directory, time_stamp, csv_val)
        
    def interface_handle_export(self):
        csv_val = (
            True if self.reports_export_file_combobox.currentText() == "CSV" else False
        )
        # ensure there is a / at the end :)
        select_directory = self.export_file_path_choice.text()
        select_directory = select_directory if select_directory.endswith("/") is True else f"{select_directory}/"
        time_stamp = str(datetime.now()).replace(":", "-")[:19]  # should always end in a /, need to validate elsewhere
        if self.reports_export_export_active_radio.isChecked():
            export_active(self, csv_val, select_directory, time_stamp)
        elif self.reports_export_export_retired_radio.isChecked():
            export_retired(self, csv_val, select_directory, time_stamp)
        elif self.reports_export_export_location_radio.isChecked():
            # cant be none...
            export_loc(
                self,
                csv_val,
                select_directory, time_stamp,
                self.reports_export_location_combobox.currentText(),
            )
        elif self.reports_export_export_date_radio.isChecked():
            # also cant be none, no null check required.. :)
            # TODO this doesn't take into account the range!!
            export_replacementdate(
                self,
                csv_val,
                select_directory,
                self.reports_export_by_date_until.date().toPyDate(),
                self.reports_export_by_date_from.date().toPyDate(),
                self.reports_export_include_overdue_checkbox.isChecked()
            )  # retired assets by year
        elif self.reports_export_export_changed_radio.isChecked():
            month = self.reports_export_export_changed_combo.currentIndex() +1
            if month == 13:
                # december -> january rollover
                month = 1
            export_changed(self, csv_val, select_directory, time_stamp, month, self.report_export_export_changed_spinbox.value())
        elif self.reports_export_export_date_radio.isChecked():
            from_date = str(self.reports_export_by_date_from.date().toPyDate())
            until_date = str(self.reports_export_by_date_until.date().toPyDate())
            export_date_range(self, csv_val, select_directory, time_stamp, from_date, until_date)
        elif self.reports_export_all_radio.isChecked():
            export_all(self, csv_val, select_directory, time_stamp)
        elif self.export_loaned_devices_radio.isChecked():
            if self.export_export_loaned_device_range_radio.isChecked():
                export_by_return_date(self, csv_val, select_directory, time_stamp, self.export_export_loaned_range_start_date.date().toPyDate(), self.export_export_loaned_range_end_date.date().toPyDate())
            elif self.export_export_loaned_all_radio.isChecked():
                export_all_return_date(self, csv_val, select_directory, time_stamp)
            else:
                self.display_message("Error!", "Please select a radio button under the 'export loaned devices' subsection [Daterange or All]")
        else:  # edge case where the user selects none of them
            self.display_message("Error!", "Please select one of the radio buttons!")

    def send_update_data_to_insert(self, index):
        # prepare everything for update_insert_page_from_obj
        # should be updated each time...
        uuid = self.main_table.item(index, 15).text()
        obj = fetch_from_uuid_to_update(self.connection, uuid)
        self.swap_to_window(1)
        self.update_insert_page_from_obj(obj)

    def update_insert_page_from_obj(
        self, inventory_obj: InventoryObject
    ):  # fill the insert page with the
        # content given from choosen updated entry
        self.insert_serial_text.setText(inventory_obj.serial)
        self.insert_name_text.setText(inventory_obj.name)
        self.insert_model_text.setText(inventory_obj.model)
        self.insert_cost_spinbox.setValue(float(inventory_obj.cost))
        cat_index = self.insert_asset_category_combobox.findText(
            inventory_obj.assetcategory
        )
        self.insert_asset_category_combobox.setCurrentIndex(cat_index)
        type_index = self.insert_asset_type_combobox.findText(inventory_obj.assettype)
        self.insert_asset_type_combobox.setCurrentIndex(type_index)
        loc_index = self.insert_asset_location_combobox.findText(
            inventory_obj.assetlocation
        )
        self.insert_asset_location_combobox.setCurrentIndex(loc_index)
        manu_index = self.insert_manufacturer_combobox.findText(inventory_obj.manufacturer)
        self.insert_manufacturer_combobox.setCurrentIndex(manu_index)
        self.insert_assigned_to_text.setText(inventory_obj.assignedto)
        if not inventory_obj.replacementdate or inventory_obj.replacementdate == "":
            inventory_obj.replacementdate = datetime.fromisoformat("2000-01-01")
        self.insert_deployment_date_fmt.setDate(inventory_obj.deploymentdate)
        self.insert_replacement_date_fmt.setDate(
            inventory_obj.replacementdate
        )
        self.insert_notes_text.setText(inventory_obj.notes)
        if inventory_obj.loandate: # if it isn't none, we can show the hidden menu
            self.insert_is_loaned_out_checkbox.setChecked(True)
            self.insert_date_loaned_date.setDate(inventory_obj.loandate)
            self.insert_date_returned_date.setDate(inventory_obj.returndate)
        if inventory_obj.status == 1:
            # retired
            self.insert_status_bool.setCurrentIndex(1)
            # same as self.hide_or_show_insert_conditional()
            # but we skip an if statement!
            self.insert_conditional_status_frame.setFixedWidth(210)
            try:
                self.insert_conditional_retirement_date_fmt.setDate(inventory_obj.retirementdate)
            except TypeError:
                pass
            
        else:
            # not retired
            self.insert_status_bool.setCurrentIndex(0)
        self.insert_active_uuid = inventory_obj.uniqueid
        # disable the fields that 'we dont want to edit'
        if inventory_obj.is_local:
            self.insert_is_local_checkbox.setChecked(True)

    def toggle_burger(self):  # toggle burger menu. TODO give it the icon
        if self.ham_menu_frame.height() == 250:
            self.ham_menu_frame.setFixedHeight(50)

        else:
            self.ham_menu_frame.setFixedHeight(250)

    def swap_to_window(self, index: int):  # change stackedwiget index
        self.stackedWidget.setCurrentIndex(index)
        # grey out button that is selected by index?

    def write_config_tell_user(self):
        self.write_config()  # what if error?
        self.display_message("Success!", "Config saved!")
        self.swap_to_window(0)  # back to main window :)

    def write_config(
        self,
    ):  # writes everything to config, called on window close (and i think alt-f4)
        # get checkbox value
        to_write = {
            "Asset Type": self.checkbox_assettype.isChecked(),
            "Manufacturer": self.checkbox_manufacturer.isChecked(),
            "Serial Number": self.checkbox_serial.isChecked(),
            "Model": self.checkbox_model.isChecked(),
            "Cost": self.checkbox_cost.isChecked(),
            "Assigned To": self.checkbox_assignedto.isChecked(),
            "Device Name": self.checkbox_name.isChecked(),
            "Asset Location": self.checkbox_assetlocation.isChecked(),
            "Asset Category": self.checkbox_assetcategory.isChecked(),
            "Deployment Date": self.checkbox_deploymentdate.isChecked(),
            "Replacement Date": self.checkbox_replacementdate.isChecked(),
            "Notes": self.checkbox_notes.isChecked(),
            "Clouded or Local": self.checkbox_is_local.isChecked(),
            "Loan Date": self.checkbox_date_loaned.isChecked(),
            "Return Date": self.checkbox_date_to_return.isChecked()
        }
        new_config = {
        "checkboxes": to_write,
        "dark_mode": self.settings_darkmode_checkbox.isChecked(),
        "backup_path": self.settings_backup_dir_text.text(),
        "default_report_path": self.export_file_path_choice.text(),
        "auto_open_report_on_create": self.settings_report_auto_open_checkbox.isChecked(),
        "top_graph_type": self.analytics_field_combobox_top.currentText(),
        "top_graph_data": self.analytics_field_combobox_bottom.currentText(),
        "invisman_ip": self.settings_ip_text.text(),
        "switch_view_on_insert": self.settings_switch_to_main_on_insert_checkbox.isChecked(),
        "opt_in_backup": self.settings_enable_backups_checkbox.isChecked(),
        "last_daily_backup": self.config["last_daily_backup"],
        "last_weekly_backup": self.config["last_weekly_backup"],
        "last_monthly_backup": self.config["last_monthly_backup"],
        "bulk_presets": self.config["bulk_presets"],
        "flagged_assets": self.config["flagged_assets"]
        }
        write_to_config(new_config)
        # update new config!!
        self.config = new_config

    def populate_table_with(
        self, data: list[TableObject], retirement_bool: bool=False
    ):  # put all of the content in the table from the db, called on startup, and
        # when updated..
        self.main_table.setSortingEnabled(False)
        self.main_table.clearContents() # remove stale items
        self.main_table.setRowCount(0)
        if len(data) == 0:
            return  # is this sort of feral?
        self.main_table.setRowCount(len(data))
        if retirement_bool:
            # this is sort of sloppy. idk
            self.main_table.setColumnCount(
                17
            )  # set the column count to the size of the first data piece
            self.main_table.setHorizontalHeaderLabels(self.default_columns + ["Retirement Date"])
        else:
            # len without retirement
            self.main_table.setColumnCount(16)
        # store the flagged assets here, and add them to the top later
        flagged_assets = sorted((asset for asset in data if asset.uniqueid in self.config["flagged_assets"]), key=lambda asset: self.config["flagged_assets"][asset.uniqueid])
        regular_assets = [asset for asset in data if asset.uniqueid not in self.config["flagged_assets"]]
        for row, rowdata in enumerate(flagged_assets + regular_assets):
            is_flagged = row < len(flagged_assets)
            for col, cell in enumerate(rowdata):
                if col == 11:
                    # this is a notes button...
                    if cell is None:
                        button = self.generate_notes_button(rowdata.uniqueid, "Add notes")
                        self.main_table.setCellWidget(row, col, button)
                    else:
                        button = self.generate_notes_button(rowdata.uniqueid, "View notes")
                        self.main_table.setCellWidget(row, col, button)
                else:
                    item = InvisManItem("" if cell is None else str(cell))
                    if is_flagged:
                        item.setBackground(QColor(255,0 ,0))
                    self.main_table.setItem(row, col, item)
                    
                
        # for col, value in enumerate(rowdata):
        #     if value is None:
        #         value = "" # cleaner interface tbh
        #     item = InvisManItem(str(value))
        #     if col == 11:
        #         if value == None: # now stored as null instead of empty string
        #             # button = self.generate_notes_button(
        #             #     data[row].uniqueid, "Add Notes"
        #             # )
        #             button = self.generate_notes_button(rowdata.uniqueid, "Add Notes")
        #             self.main_table.setCellWidget(row, col, button)
        #         else:
        #             button = self.generate_notes_button(
        #                 data[row].uniqueid, "View Notes"
        #             )
        #             self.main_table.setCellWidget(row, col, button)
        #     else:
        #         self.main_table.setItem(row, col, item)
        # # maybe i should've done more research and done the silly view / model approach ...
        # for count, (rowdata, _date_added) in enumerate(flagged_assets):
        #     self.main_table.insertRow(count) # insert x amount of rows at top
        #     for col_num, cell in enumerate(rowdata): # yes, row data is stale, but it provide the correct length...
        #         log.debug("setting cell bkg and value:", count, col_num)
        #         try:
        #             self.main_table.setItem(count, col_num, InvisManItem(str(cell)))
        #             self.main_table.item(count, col_num).setBackground(QColor(255, 0, 0))
        #         except AttributeError:
        #             log.debug("attirbute error for:", count,col_num, "skipping...")
        #             pass
        self.main_table.setSortingEnabled(True)            
            # if our row is retired, we'll make that known by changing the background color of the cell!            
        # ok the concept now is that if there is a retirement date, it is retired.
        # this stupid color *stuff* is horrible. impossible to set it correctly. keeps bugging
        # for row, rowdata in enumerate(data):
        #     item = QTableWidgetItem(str(row))
        #     log.debug(f'statu: {rowdata.status}')
        #     if rowdata.status == 1:
        #         item.setForeground(QColor(200, 0, 0))
        #     self.main_table.setVerticalHeaderItem(row, item)
        # log.debug("\n")
    def generate_notes_button(
        self, uuid: str, display: str
    ):  # uuid so we can update to the right column
        button = QPushButton()
        button.setText(display)
        button.clicked.connect(lambda: self.display_notes(uuid))
        return button

    def generate_extra_add_button(self, uuid):
        button = QPushButton()
        button.setText("+")
        button.clicked.connect(lambda: self.extra_table_add_to_buffer(uuid, 1))
        return button

    def generate_extra_minus_button(self, uuid):
        button = QPushButton()
        button.setText("-")
        button.clicked.connect(lambda: self.extra_table_add_to_buffer(uuid, -1))
        return button

    def extra_table_add_to_buffer(self, uuid: str, change):
        # this is how we will handle the whole +1 or -1 equipment steps
        # im choosing this because if we dont have some buffer, the user might click it accidentally, or click it twice
        # and that could cause inconsistencies, and the user might be like "oh i have no clue what the originial data was" and now the count is inaccurate
        if change == -1:
            decrease_extra_by_one(self.connection, uuid)
        else:
            increase_extra_by_one(self.connection, uuid)
        # maybe there is some method to do here where we selectively update only the single row (based on uuid)..
        # but honestly, overhead of refreshing whole table is not that bad
        self.populate_extra_table()
            

    def display_notes(self, uuid: str):  # open the note-editing window
        # will be a text box
        self.active_notes_window = NotesWindow(self.connection, uuid)
        self.active_notes_window.show()
        position = self.pos()
        position.setX(position.x() + 250)
        position.setY(position.y() + 250)
        self.active_notes_window.move(position)

    def display_generic_json(self, target: str):  # open the json editing window
        self.active_json_window = GenericAddJsonWindow(target, self)
        self.active_json_window.show()
        position = self.pos()
        position.setX(position.x() + 250)
        position.setY(position.y() + 250)
        self.active_json_window.move(position)

    def display_extra_window(self, uuid=None):
        self.new_extra_window = ExtraWindow(self.connection, uuid, self.populate_extra_table)
        self.new_extra_window.show()
        position = self.pos()
        position.setX(position.x() + 250)
        position.setY(position.y() + 250)
        self.new_extra_window.move(position)

    def display_bulk_insert_window(self):
        self.new_bulk_window = BulkWindow(self)
        self.new_bulk_window.show()
        position = self.pos()
        position.setX(position.x() + 250)
        position.setY(position.y() + 250)
        self.new_bulk_window.move(position)
        

    def export_graph(self, top: bool):
        if top:
            data = self.analytics_field_combobox_top.currentText()
            chart_type = self.analytics_field_combobox_top_2.currentText()
        else:
            data = self.analytics_field_combobox_bottom.currentText()
            chart_type = self.analytics_field_combobox_bottom_2.currentText()
        # TODO what is the logic here ? ^^^^
        self.active_export_graph_window = ExportGraph(self, top)
        self.active_export_graph_window.show()
        position = self.pos()
        position.setX(position.x() + 250)
        position.setY(position.y() + 250)
        self.active_export_graph_window.move(position)

    def refresh_combobox(self, target: str):  # give the comboboxes their items
        # also i dont think its possible to have a placeholder value (e.g. "") which disapears on click
        if target == "Category":
            self.insert_asset_category_combobox.clear()
            self.insert_asset_category_combobox.addItem("")
            self.insert_asset_category_combobox.addItems(self.refresh_asset_category(self.connection))
        elif target == "Type":
            self.insert_asset_type_combobox.clear()
            self.insert_asset_type_combobox.addItem("")
            self.insert_asset_type_combobox.addItems(self.refresh_asset_types(self.connection))
        elif target == "Manufacturer":
            self.insert_manufacturer_combobox.clear()
            self.insert_manufacturer_combobox.addItem("")
            self.insert_manufacturer_combobox.addItems(self.refresh_manufacturer(self.connection))
        else:
            self.insert_asset_location_combobox.clear()
            self.insert_asset_location_combobox.addItem("")
            self.insert_asset_location_combobox.addItems(self.refresh_asset_location(self.connection))

    def check_data_and_insert(
        self,
    ):  # either inserts or updtes based on uuid field presence
        if self.insert_is_loaned_out_checkbox.isChecked():
            loan_date = self.insert_date_loaned_date.text()
            return_date = self.insert_date_returned_date.text()
        else:
            loan_date, return_date = None, None
        if self.insert_active_uuid == "":
            obj = create_inventory_object(
                self.insert_asset_type_combobox.currentText(),
                self.insert_manufacturer_combobox.currentText(),
                self.insert_serial_text.text(),
                self.insert_model_text.text(),
                self.insert_cost_spinbox.text(),
                self.insert_assigned_to_text.text(),
                self.insert_name_text.text(),
                self.insert_asset_location_combobox.currentText(),
                self.insert_asset_category_combobox.currentText(),
                self.insert_deployment_date_fmt.text(),
                self.insert_replacement_date_fmt.text(),
                None if self.insert_status_bool.currentText() == "Active" else self.insert_conditional_retirement_date_fmt.text(),
                self.insert_notes_text.toPlainText(),
                self.insert_status_bool.currentText(),
                self.insert_is_local_checkbox.isChecked(),
                loan_date,
                return_date
            )
            new_entry(self.connection, obj)
        else:
            # we are updating an existing entry! (since the uuid string was set)
            obj = InventoryObject(
                self.insert_asset_type_combobox.currentText(),
                self.insert_manufacturer_combobox.currentText(),
                self.insert_serial_text.text(),
                self.insert_model_text.text(),
                self.insert_cost_spinbox.text(),
                self.insert_assigned_to_text.text(),
                self.insert_name_text.text(),
                self.insert_asset_location_combobox.currentText(),
                self.insert_asset_category_combobox.currentText(),
                self.insert_deployment_date_fmt.text(),
                self.insert_replacement_date_fmt.text(),
                None if self.insert_status_bool.currentText() == "Active" else self.insert_conditional_retirement_date_fmt.text(),
                self.insert_notes_text.toPlainText(),
                self.insert_is_local_checkbox.isChecked(),
                self.insert_status_bool.currentText(),
                loan_date,
                return_date,
                self.insert_active_uuid
                
            )
            update_full_obj(self.connection, obj)
        self.set_insert_data_to_default()
        if self.config["switch_view_on_insert"] is True:
            self.swap_to_window(0)
        # intentional choice here to not update the graphs, seems too expensive to call each time, and to see if data was even changed
        # from the current view.
        self.refresh_table()

    def set_insert_data_to_default(
        self,
    ):  # reset the insert data. Called when clearing page (btn) or inserting / updating
        today = self.today
        # order still persists from pre-revamp. doesnt matter!
        self.insert_serial_text.setText("")
        self.insert_manufacturer_combobox.setCurrentIndex(0)
        self.insert_model_text.setText("")
        self.insert_cost_spinbox.setValue(0.00)
        self.insert_asset_category_combobox.setCurrentIndex(0)  # to the empty string!
        self.insert_asset_type_combobox.setCurrentIndex(0)
        self.insert_asset_location_combobox.setCurrentIndex(0)
        self.insert_assigned_to_text.setText("")
        self.insert_deployment_date_fmt.setDate(today)
        self.insert_replacement_date_fmt.setDate(today)
        self.insert_conditional_retirement_date_fmt.setDate(today)
        self.insert_notes_text.setText("")
        self.insert_status_bool.setCurrentIndex(0)
        self.insert_active_uuid = ""  # reset the uuid, so it doesn't persist
        self.insert_name_text.setText("")
        self.hide_or_show_insert_conditional()  # ig the program won't know when to redraw it?
        # so in theory, if you insert with it visible, 
        # also re-enable all the potentially disabled boxes:
        self.insert_asset_type_combobox.setDisabled(False)
        self.insert_asset_category_combobox.setDisabled(False)
        self.insert_manufacturer_combobox.setDisabled(False)
        self.insert_serial_text.setDisabled(False)
        self.insert_model_text.setDisabled(False)
        self.insert_cost_spinbox.setDisabled(False)
        self.insert_asset_category_combobox.setDisabled(False)
        self.insert_deployment_date_fmt.setDisabled(False)
        self.insert_is_local_checkbox.setChecked(False)
        self.insert_is_loaned_out_checkbox.setChecked(False)
        self.insert_date_loaned_date.setDate(today)
        self.insert_date_returned_date.setDate(today)

    def set_table_size_and_headers(self, headers: list[str]):  # only called on startup
        # kept sort of abigious since headers can be changed. if it was always all the headers it could be hardcoded
        headers.append(
            "UUID"
        )  # appended since other parts rely on the headers passed in, and they don't want that
        length = len(headers)
        self.main_table.setColumnCount(length)
        self.main_table.setHorizontalHeaderLabels(headers)
        # set the sizes of certain columns as needed
        for count, column_title in enumerate(headers):
            if column_title == "Asset Category":
                # maybe value should be calculated based off the longest string from the relevant json
                self.main_table.setColumnWidth(count, 150)
            elif column_title == "Replacement Date":
                self.main_table.setColumnWidth(count, 120)
        # alternating row colors :D
        self.main_table.setAlternatingRowColors(True)
        # sets the UUID to be hidden
        self.main_table.setColumnHidden(length - 1, True)  # must be done here

    def set_extra_headers(self):
        headers = ["Name", "Manufacturer", "-", "Count", "+", "Reserved", "Notes", "uniqueid(hidden)"]
        self.extra_table.setHorizontalHeaderLabels(headers)
        self.extra_table.setAlternatingRowColors(True)
        self.extra_table.setColumnHidden(len(headers) -1, True)

    def filter_all_columns(
        self, word: str
    ):  # filters the columns. doesn't check notes.
        for row_num in range(self.main_table.rowCount()):
            match = False
            for col_num in range(self.main_table.columnCount()):
                cell = self.main_table.item(row_num, col_num)
                if cell is None:
                    continue
                else:
                    cell_content = cell.text()
                    if re.search(word, cell_content, re.IGNORECASE):
                        match = True
                        break
            if match is False:
                self.main_table.setRowHidden(row_num, True)

    def filter_certain_column(self, word: str, column: int):  # also cannot check notes
        for row_num in range(self.main_table.rowCount()):
            match = False
            for col_num in range(self.main_table.columnCount()):
                if col_num != column:
                    continue
                cell = self.main_table.item(row_num, col_num)
                if word.lower() in cell.text().lower():
                    match = True
                    break  # break is logically implied, but since it would search meaningless columns...
            if match is False:
                self.main_table.setRowHidden(row_num, True)

    def handle_filter_request(self):  # what the filter button calls
        # we don't want to filter already filtered content, so we reset the stuff to default
        for count in range(self.main_table.rowCount()):
            self.main_table.setRowHidden(count, False)
        word = self.filter_user_text.text()
        category = self.filter_options_combobox.currentText()
        if category != "Global":
            column = self.default_columns.index(category)
            self.filter_certain_column(word, column)
        else:
            self.filter_all_columns(word)

    def clear_filter(
        self,
    ):  # clear the text in the filter, and un-hide the columns, called by button
        for count in range(self.main_table.rowCount()):
            self.main_table.setRowHidden(count, False)
        self.filter_user_text.setText("")
        self.filter_options_combobox.setCurrentIndex(0)

        
    def try_retire_row(self, uuid):
        try:
            retire_from_uuid(self.connection, uuid)
            self.refresh_table()
        except AttributeError as e:
            log.debug("fail!!", e)
            # this is the case where the user.. misses? a row
            pass

    def try_unretire_row(self, uuid):
        try:
            unretire_from_uuid(self.connection, uuid)
            # self.toggle_retired_assets()
            self.refresh_table()
            # refresh table...?
        except AttributeError:
            pass

    def try_update_row(self, position):
        try:
            self.send_update_data_to_insert(self.main_table.itemAt(position).row())
        except AttributeError as e:
            # this is the case where the user.. misses? a row
            log.debug("HEY!?!", e)
            pass

    def serial_input_typed(self):
        # this is what we call when the serial number field is typed in
        # we do a check to see if that serial number exists in our db.
        # if it does exist, we enable the button & allow the user to import from that serial number
        serial_str = self.insert_serial_text.text()
        # we could probably cache this and make it quicker. Not that ive ever noticed poor performance on this...
        da_list = fetch_all_serial(self.connection)
        if serial_str == "":
            self.insert_serial_is_unique_button.setEnabled(False)
            self.insert_serial_is_unique_button.setText("cant import empty SN")
        elif serial_str in da_list:
            self.insert_serial_is_unique_button.setEnabled(True)
            self.insert_serial_is_unique_button.setText("S/N Exists. Click to import")
        else:
            self.insert_serial_is_unique_button.setEnabled(False)
            self.insert_serial_is_unique_button.setText("Unique")

    def name_input_typed(self):
        name_str = self.insert_name_text.text().lower()
        da_list = fetch_all_name(self.connection)
        if name_str == "":
            self.insert_name_status_label.setText("Empty name")
        elif name_str in da_list:
            self.insert_name_status_label.setText("Name Exists")
        else:
            self.insert_name_status_label.setText("Name Unique")

    def model_input_typed(self):
        # tries to derive other information from the model
        # im not really sure if this should be hardcoded, or something that you can edit...?
        # i will hardcode it for now, and maybe we can change it another time
        # could be represented by json, sort of like:
        # {"type": "model",
        # "target": "Latitude",
        # "derived_values": ["Assettype": "Laptop", "Manufacturer": "Dell"]}
        model_str = self.insert_model_text.text().lower()
        # ineffecient? better way to do it?
        if model_str in ["dell", "latitude"]:
            # should we be getting index and setting to index??
            self.insert_asset_type_combobox.setCurrentText("Laptop")
            self.insert_manufacturer_combobox.setCurrentText("Dell")
            self.insert_asset_category_combobox.setCurrentText("User Hardware")
        if model_str in ["optiplex"]:
            self.insert_asset_type_combobox.setCurrentText("Desktop")
            self.insert_manufacturer_combobox.setCurrentText("Dell")
            self.insert_asset_category_combobox.setCurrentText("User Hardware")
            # we could do cost as well if it 

        
    def pull_unique_uuid_data(self):
        # this happens when the user clicks the button next to "serial #" on the add page when
        # the text inside the serial # lineedit already exists.
        # it invites the user to edit that gives object, based on the serial number identifier
        obj = fetch_by_serial(self.connection, self.insert_serial_text.text())
        self.update_insert_page_from_obj(obj)
        self.swap_to_window(1)

    def create_db_connection(self, invisman_server_ip) -> None | psycopg2.extensions.connection:
        # okay, so we create our ssh tunnel, and our connection through it. we return the connection. I don't see why this won't live long...
        # maybe we can't do this in a function? maybe? idk.
        # ok secondary problem (that will be solved soon i hope) is credentials. i think the best way to do it is to
        # force users to set some credentials in windows cred manager (ssh password. for now)
        # and we can pull them out with keyring
        try:
            # get_credential retreives both the username and pw
            invisman_cred = get_credential("invisman", None)
            ssh_cred = get_credential("invisman_sshkey", None)
            server = SSHTunnelForwarder((invisman_server_ip, 22), ssh_pkey=ssh_cred.username, ssh_username=invisman_cred.username, ssh_private_key_password=ssh_cred.password, remote_bind_address=("127.0.0.1", 5432))
            server.start()
            return connect(dbname="invisman", user=invisman_cred.username, password=invisman_cred.password, host="127.0.0.1", port=server.local_bind_port)
        except (AttributeError, PermissionError, BaseSSHTunnelForwarderError) as e: # when the settings are not valid..
            log.debug("The error is:", e)
            return None
        # ok so user and pw need to both be pulled, not just pw
        # these will live inside of windows credentials manager "invisman". has both username and password
            
    def force_sync(self):
        # this is only called from the thread function.
        # self.populate_table_with(fetch_all_enabled_for_table(self.connection), False)
        self.refresh_table()
        
    # will always populate withi default data. we will be able to sort it as well
    def populate_extra_table(self):
        extra_data = fetch_all_extras(self.connection)
        self.extra_table.setSortingEnabled(False)
        if len(extra_data) == 0:
            return
        self.extra_table.setRowCount(len(extra_data))
        # there will be 7 columns visible: item, manufacturer, count, button to remove one from count, button to add one to count, reserved, notes
        self.extra_table.setColumnCount(8) # 8 is correct, we have to remember the uuid column...
        # so, is it stupid to insert two "null"-type of rows that are meant to be consumed by the iterator when making the buttons?
        # or is it smarter to manually assign the rows? im choosing adding the null operator lol, maybe the .insert is expensive?
        for row_num, row in enumerate(extra_data):
            but_plus = self.generate_extra_add_button(row[6])
            but_minus = self.generate_extra_minus_button(row[6])
            self.extra_table.setCellWidget(row_num, 2, but_minus)
            self.extra_table.setCellWidget(row_num, 4, but_plus)
            
            for column_num, cell_data in enumerate(row):
                if column_num == 0:
                    item = QTableWidgetItem(str(cell_data))
                    self.extra_table.setItem(row_num, 0, item)
                if column_num == 1:
                    item = QTableWidgetItem(str(cell_data))
                    self.extra_table.setItem(row_num, 1, item)
                if column_num == 2:
                    item = QTableWidgetItem(str(cell_data))
                    self.extra_table.setItem(row_num, 3, item)
                elif column_num == 4:
                    item = QTableWidgetItem(str(cell_data))
                    self.extra_table.setItem(row_num, 5, item)
                elif column_num == 5:
                    # notes
                    item = QTableWidgetItem(str(cell_data))
                    self.extra_table.setItem(row_num, 6, item)
                elif column_num == 6:
                    item = QTableWidgetItem(str(cell_data))
                    self.extra_table.setItem(row_num, 7, item)
        self.extra_table.setSortingEnabled(True)

    def handle_backup_callback(self, backup_state):
        # backup_state can be: d, w, m, None
        # this function receives a pysignal from db\backup.py denoting if anything was backed up, and we will update the cache for last backup
        today = str(datetime.today().date())
        if backup_state == "m": # monthly
            self.config["last_monthly_backup"] = today
        elif backup_state == "w": # weekly
            self.config["last_weekly_backup"] = today
        else: # we are returning a date, which is when the daily backup was taken
            # replace the oldest date with today (oldest is backup_state, remember?). also list comph goated
            x = [today if item == backup_state else item for item in self.config["last_daily_backup"]]
            self.config["last_daily_backup"] = x
                

    def intune_filedialog(self):
        filedia = QFileDialog(self)
        filedia.setFileMode(QFileDialog.FileMode.AnyFile)
        path = filedia.getOpenFileUrl(self)
        if path is not None and path != "":
            log.debug(path[0].fileName())
            self.reports_utilities_intune_file_path.setText(path[0].toLocalFile())
            
    def intune_import_filedialog(self):
        filedia = QFileDialog(self)
        filedia.setFileMode(QFileDialog.FileMode.AnyFile)
        path = filedia.getOpenFileUrl(self)
        if path is not None and path != "":
            log.debug(path[0].fileName())
            self.reports_utilities_import_intune_text.setText(path[0].toLocalFile())

    def refresh_table(self):
        # this will refresh the table from database
        if self.checkbox_view_retired_assets.isChecked():
            self.populate_table_with(
                fetch_all_for_table(self.connection), True)  # this will overwrite any filters / views
        else:
            self.populate_table_with(
                fetch_all_enabled_for_table(self.connection), False)
         # this will overwrite any filters / views
        if self.filter_user_text.text() != '': # if there is nothing to filter by, don't filter. shrimple as that :shrimp:
            self.handle_filter_request()

