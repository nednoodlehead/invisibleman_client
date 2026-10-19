# will be used to write to /volatile/assetcategory.json
# format is: <Category>: <years until replacement>
# e.g. {"HARDWARE": 4}
import json
import logging
log = logging.getLogger(__name__)

# remember, when updating this, update ui_functions\write_config's "to_write" var
authoriative_json = {
    "checkboxes": None,
    "dark_mode": True,
    "backup_path": "C:/",
    "default_report_path": "C:/",
    "auto_open_report_on_create": True,
    "show_flagged_assets_outside_of_query": False,
    "top_graph_type": "Line",
    "top_graph_data": "Manufacturer",
    "invisman_ip": "192.168.1.1",
    "switch_view_on_insert": True,
    "opt_in_backup": False,
    "last_daily_backup": ["2001-01-01", "2001-01-02", "2001-01-03"],
    "last_weekly_backup": "2001-01-01",
    "last_monthly_backup": "2001-01-01",
    "bulk_presets": [],
    "flagged_assets": {} # {"serial": <serial num>, "date": <date_added>}. so we can sort by date, keep oldest at top...?
    # maybe in future, option for oldest at top or bottom???
}

default_json = {
    "checkboxes": {
        "Asset Type": True,
        "Manufacturer": True,
        "Serial Number": True,
        "Model": True,
        "Cost": True,
        "Assigned To": True,
        "Device Name": True,
        "Asset Location": True,
        "Asset Category": True,
        "Deployment Date": True,
        "Replacement Date": True,
        "Notes": True,
        "Clouded or local": True,
        "Loan Date": True,
        "Return Date": True
    },
    "dark_mode": True,
    "backup_path": "c:/",
    "default_report_path": "C:/",
    "auto_open_report_on_create": True,
    "show_flagged_assets_outside_of_query": False,
    "top_graph_type": "Line",
    "top_graph_data": "Manufacturer",
    "invisman_ip": "192.168.1.1",
    "switch_view_on_insert": True,
    "opt_in_backup": False, # if the user wants to consent to backups on their device
    "last_daily_backup": ["2001-01-01", "2001-01-02", "2001-01-03"],
    "last_weekly_backup": "2001-01-01",
    "last_monthly_backup": "2001-01-01",
    "bulk_presets": [],
    "flagged_assets": {}
}


def add_to_asset_list(conn, name: str, years: int):
    # ok, so now the "json" lives on the server inside of the "config" table, so we query that.
    # also, this adding to list here WILL NOT check for duplicates, it is up to the inserter to not be a moron
    cur = conn.cursor()
    fixed_str = f'{name}@{years}'
    log.debug("Adding asset type -> years into server config", fixed_str)
    cur.execute("insert into config values (Category, %s)", (fixed_str,))
    conn.commit()
    # we will also call this to refresh our config from the server! for the funny edge cases wherewe add a value, then try to use it
    


def add_to_type_or_location(conn, new: str, type_or_loc: str):
    cur = conn.cursor()
    log.debug("adding to config: type / location", type_or_loc, new)
    # type or loc needs to have a capital letter at the beginning...
    cur.execute("insert into config values (%s, %s)", (type_or_loc, new))
    conn.commit()


def read_from_config() -> dict:
    try:
        with open("./volatile/config.json", "r") as f:
            raw = json.load(f)
    except (FileNotFoundError, json.decoder.JSONDecodeError):
        with open("./volatile.config.json", "w") as f:
            f.write(json.dumps(default_json, indent=4))
            return default_json
    for key, val in authoriative_json.items():
        if key not in raw.keys():
            log.info("missing key detected, will insert it.", key)
            raw[key] = val
    return raw


def write_to_config(pre_json: dict):
    # completely overwrite the current config
    with open("./volatile/config.json", "w") as w:
        prep = json.dumps(pre_json, indent=4)
        w.write(prep)
