import datetime
from dateutil.relativedelta import relativedelta
import json
from uuid import uuid4


# should match the schema of /db/create_db.create_db()
class InventoryObject:
    def __init__(
        self,
        assettype: str,
        manufacturer: str,
        serial: str,
        model: str,
        cost: float,
        assignedto: str,
        name: str,
        assetlocation: str,
        assetcategory: str,
        deploymentdate: datetime.date,
        replacementdate: datetime.date,
        retirementdate: datetime.date | None,
        notes: str,
        is_local: bool,
        status: bool,
        loandate: datetime.date | None,
        returndate: datetime.date | None,
        uniqueid: str
    ):
        self.assettype = assettype
        self.manufacturer = manufacturer
        self.serial = serial
        self.model = model
        self.cost = cost
        self.assignedto = assignedto
        self.name = name
        self.assetlocation = assetlocation
        self.assetcategory = assetcategory
        self.deploymentdate = deploymentdate
        self.replacementdate = replacementdate
        self.retirementdate = retirementdate
        self.notes = notes  # other notes about the item
        self.is_local = is_local
        self.status = status
        self.uniqueid = uniqueid  # uuid-4 for the device
        self.loandate = loandate
        self.returndate = returndate

    def validate(self) -> str | None: # string is error, none is okay (please rust Result<> save me)
        """
            called in the bulk_insert_window after we construct a bunch of these
            we just want to ensure we raise an error here (and non-panicking) and inform the user of what is wrong
            first, we check that all string-based fields either are strings, or can be casted to string
            we'll also try to convert the datetime (only deploymentdate is needed) to a datetime obj
            try to convert booleans (status, is_local) to bool
        """
        for stringable in (self.assettype, self.manufacturer, self.serial, self.model, self.assignedto, self.name, self.assetlocation, self.assetcategory, self.notes):
            if not isinstance(stringable, str):
                try:
                    stringable = str(stringable)
                except ValueError:
                    return f"Failure converting value: '{stringable}' to string"
        if self.deploymentdate is None and not isinstance(self.deploymentdate, datetime.date):
            try:
                datetime.date.fromisoformat(self.deploymentdate)
            except ValueError:
                return "Failure converting date: '{self.deploymentdate}' to datetime object. Is this date in iso 8601 format?"
        
        
    @staticmethod
    def init_empty():
        return InventoryObject("", "", "", "", 0.0, "", "", "", "", datetime.date.today(), datetime.date.today(), datetime.date.today(), "", False, False, datetime.date.today(), None, str(uuid4()))

    def __iter__(self):
        yield self.assettype
        yield self.manufacturer
        yield self.serial
        yield self.model
        yield self.cost
        yield self.assignedto
        yield self.name
        yield self.assetlocation
        yield self.assetcategory
        yield self.deploymentdate
        yield self.replacementdate
        yield self.retirementdate
        yield self.notes  # other notes about the ite
        yield self.is_local
        yield self.status
        yield self.loandate
        yield self.returndate
        yield self.uniqueid  # uuid-4 for the devic

    def __str__(self):
        return f'{self.serial} | {self.name}'

    def __repr__(self):
        return f'{self.serial} | {self.name}'


def create_inventory_object(
    assettype: str,
    manufacturer: str,
    serial: str,
    model: str,
    cost: float,
    assignedto: str,
    name: str,
    assetlocation: str,
    assetcategory: str,
    deploymentdate: datetime.date,
    replacementdate: datetime.date,
    retirementdate: datetime.date | None,
    notes: str,
    status: str,  # active | retired
    is_local: bool,
    loandate: datetime.date | None,
    returndate: datetime.date | None,
) -> InventoryObject:
    # with open(".\\volatile\\assetcategory.json") as f:  # what was the purpose of this ..?
    #     raw_json = json.load(f)
    id = str(uuid4())
    return InventoryObject(
        assettype, 
        manufacturer,
        serial,
        model,
        cost,
        assignedto,
        name,
        assetlocation,
        assetcategory,
        deploymentdate,
        replacementdate,
        retirementdate,
        notes,
        is_local,
        False if status.lower() == "active" else True,
        loandate,
        returndate,
        id
    )


class TableObject:
    # same as inventory object, but retirementdate and status are omitted
    def __init__(
        self,
        assettype: str,
        manufacturer: str,
        serial: str,
        model: str,
        cost: float,
        assignedto: str,
        name: str,
        assetlocation: str,
        assetcategory: str,
        deploymentdate: datetime.date,
        replacementdate: datetime.date,
        retirementdate: datetime.date,
        notes: str,
        is_local: bool,
        status: bool,
        loandate: datetime.date | None,
        returndate: datetime.date | None,
        uniqueid: str,  # not displayed, kept as hidden column
        
    ):
        self.assettype = assettype
        self.manufacturer = manufacturer
        self.serial = serial
        self.model = model
        self.cost = cost
        self.assignedto = assignedto
        self.name = name
        self.assetlocation = assetlocation
        self.assetcategory = assetcategory
        self.deploymentdate = deploymentdate
        self.replacementdate = replacementdate
        self.retirementdate = retirementdate
        self.notes = notes
        self.is_local = is_local
        self.status = status
        self.loandate = loandate
        self.returndate = returndate
        self.uniqueid = uniqueid

    def __iter__(self):
        yield self.assettype
        yield self.manufacturer
        yield self.serial
        yield self.model
        yield self.cost
        yield self.assignedto
        yield self.name
        yield self.assetlocation
        yield self.assetcategory
        yield self.deploymentdate
        yield self.replacementdate
        yield self.notes
        yield self.is_local
        yield self.loandate
        yield self.returndate
        # yield self.status <- this messed with right click -> 'update' pulling 'None'
        yield self.uniqueid
        # makes it so active assets have an empty cell under "retirement date"
        # that is how we differenciate retired vs not retired
        yield "" if not self.retirementdate else self.retirementdate

    def __len__(self):
        return 17

    def __str__(self):
        return f"table_Object: {self.name, self.assignedto} uuid: {self.uniqueid}"

    def __repr__(self):
        return f"table_Object: {self.name, self.serial, self.uniqueid}"

# this is the object that represents a new entry in our periphreal inventory (idc how you spell it)
class ExtraObject:
    def __init__(self, item: str, manufacturer: str, count: int, low_amount: int, reserved: str, notes: str, uniqueid: None | str) -> None:
           self.item = item
           self.manufacturer = manufacturer
           self.count = count
           self.low_amount = low_amount
           self.reserved = reserved
           self.notes = notes
           if not uniqueid:
               self.uniqueid = str(uuid4())
           else:
               self.uniqueid = uniqueid
    def __iter__(self):
        yield self.item
        yield self.manufacturer
        yield self.count
        yield self.low_amount
        yield self.reserved
        yield self.notes
        yield self.uniqueid
