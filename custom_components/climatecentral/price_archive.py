"""Last observed monthly estimates; completed months can never be reopened."""
import logging
from homeassistant.helpers.storage import Store
from .pricing import advance_months, month_key

_LOGGER=logging.getLogger(__name__)


class PriceArchive:
    def __init__(self,hass,entry):
        self.store=Store(hass,1,"climatecentral.price_months."+entry.entry_id)
        self.target=entry.data["entity"]
        self.months={}
        self.active_month=None
        self.error=False

    async def load(self):
        try:
            stored=await self.store.async_load()
            if stored is not None:
                if stored.get("target")!=self.target or not isinstance(stored.get("months"),dict):
                    raise ValueError("Invalid price archive")
                months=stored["months"]
                for key,row in months.items():
                    month_key(key)
                    if not isinstance(row,dict):
                        raise ValueError("Invalid archive row")
                active=stored.get("active_month") or max(months,default=None)
                if active is not None and month_key(active)<max(months,default=active):
                    raise ValueError("Invalid active month")
                self.months,self.active_month=months,active
        except (OSError,ValueError,TypeError,AttributeError):
            self.error=True
            _LOGGER.exception("Price archive invalid; preserving original")

    async def update(self,data):
        if not self.error:
            try:
                new,active=advance_months(self.months,self.active_month,data)
                if new!=self.months or active!=self.active_month:
                    await self.store.async_save({"target":self.target,"months":new,"active_month":active})
                    self.months,self.active_month=new,active
            except (OSError,ValueError,TypeError,KeyError):
                self.error=True
                _LOGGER.exception("Price archive write failed")
        return {"months":self.months,"active_month":self.active_month,"status":"error" if self.error else "ready"}
