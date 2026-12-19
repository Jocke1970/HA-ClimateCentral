const fs=require('fs'),vm=require('vm'),assert=require('assert'),path=require('path');
const registry={};global.HTMLElement=class{attachShadow(){this.shadowRoot={addEventListener(){},innerHTML:''};}};
global.customElements={get:k=>registry[k],define:(k,v)=>registry[k]=v};global.window={};
vm.runInThisContext(fs.readFileSync(path.join(__dirname,'../www/lyfco_12k_duo/climatecentral-card.js'),'utf8'));
const c=new registry['climatecentral-card'](),id='climate.lyfco_12k_duo',fault='binary_sensor.lyfco_12k_duo_problem';
c.setConfig({entity:id,language:'sv',power_entity:'sensor.power',room_temperature_entity:'sensor.room',fault_entity:fault,energy_expanded:true,show_analytics_default:true,performance:{enabled:true}});
let calls=0;
const state=(mode,code,stamp=new Date().toISOString())=>({states:{
 [id]:{state:mode,attributes:{hvac_modes:['off','heat'],temperature:23,current_temperature:20}},
 [fault]:{state:mode==='unavailable'?'on':'off',attributes:{fault_code:code}},
 'sensor.power':{state:'793',last_updated:stamp,attributes:{unit_of_measurement:'W'}},
 'sensor.room':{state:'20',attributes:{unit_of_measurement:'°C'}},
 'binary_sensor.climatecentral_lyfco_connectivity':{state:'off',attributes:{target:id,today:{outages:1,disconnected_seconds:300},month:{outages:2,disconnected_seconds:400,availability_pct:99.1}}}
 },callService:()=>{calls++}});
c.hass=state('unavailable',null);
let h=c.shadowRoot.innerHTML;assert(h.includes('head cc-offline')&&h.includes('mdi:wifi-off')&&h.includes('Kommunikationsbortfall · 793 W · Drift est.'));
assert(h.includes('Ej verifierbar')&&!h.includes('sub fault-active')&&h.includes('Offline idag')&&h.includes('99,1 %'));
(async()=>{
 await c._click({target:{closest:()=>({dataset:{action:'power',value:''}})}});
 assert.equal(calls,0);
 c.hass=state('unavailable',null,new Date(Date.now()-600000).toISOString());
 assert(c.shadowRoot.innerHTML.includes('Senast 793 W')&&!c.shadowRoot.innerHTML.includes('793 W · Drift est.'));
 c.hass=state('off',0);
 assert(!c.shadowRoot.innerHTML.includes('class="head cc-offline"'));
 c.hass=state('unknown',null);
 assert(c.shadowRoot.innerHTML.includes('Anslutning okänd'));
 console.log('PASS: offline amber header, stale power label, external temperature/fault separation, diagnostic stats, disabled commands and recovery');
})().catch(err=>{console.error(err);process.exit(1)});
