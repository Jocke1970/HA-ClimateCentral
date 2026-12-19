"""Durable last observed month estimate. Closed months are never repriced."""
import logging
from homeassistant.helpers.storage import Store

_LOGGER=logging.getLogger(__name__)


class PriceArchive:
    def __init__(self,hass,entry):
        self.store=Store(hass,1,"climatecentral.price_months."+entry.entry_id)
        self.target=entry.data["entity"]
        self.months={}
        self.error=False

    async def load(self):
        try:
            stored=await self.store.async_load()
            if stored is not None:
                if stored.get("target")!=self.target or not isinstance(stored.get("months"),dict):
                    raise ValueError("Invalid price archive")
                self.months=stored["months"]
        except (OSError,ValueError,TypeError,AttributeError):
            self.error=True
            _LOGGER.exception("Price archive invalid; preserving original")

    async def update(self,data):
        month=data["month"]
        price=data["monthly_price"]
        if not self.error and price is not None and price.get("month")==month and month>=max(self.months,default=month):
            old=self.months.get(month)
            row={"month":month,"price":price["value"],"source":price["source"],
                 "energy_kwh":data["monthly_kwh"],"cost_sek":data["monthly_estimate_sek"],
                 "kind":"last_observed_estimate"}
            if old and row["energy_kwh"] is None and old.get("energy_kwh") is not None:
                return {"months":self.months,"status":"ready"}
            # Leave older months immutable. Save only changing observations.
            if old is None or any(old.get(k)!=v for k,v in row.items()):
                row["observed_at"]=data["calculated_at"]
                new={**self.months,month:row}
                try:
                    await self.store.async_save({"target":self.target,"months":new})
                    self.months=new
                except (OSError,ValueError,TypeError):
                    self.error=True
                    _LOGGER.exception("Price archive write failed")
        return {"months":self.months,"status":"error" if self.error else "ready"}
