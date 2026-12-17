const fs=require('fs'),vm=require('vm'),assert=require('assert'),path=require('path');
const registry={};global.HTMLElement=class{attachShadow(){this.shadowRoot={addEventListener(){},innerHTML:''};}};
global.customElements={get:k=>registry[k],define:(k,v)=>registry[k]=v};global.window={};
vm.runInThisContext(fs.readFileSync(path.join(__dirname,'../www/lyfco_12k_duo/climatecentral-card.js'),'utf8'));
const c=new registry['climatecentral-card'](),id='climate.lyfco_12k_duo';
c.setConfig({entity:id,language:'sv',energy_expanded:true,show_analytics_default:true});
const row={cycles:{starts:2},defrost:{reported:0,suspected:1},economy:{net_sensible:{direct_saving:3.2,gas_saving:null,direct_seconds:60,gas_seconds:0}},meter_seconds:60,electricity_kwh:1.23,estimated_active_seconds:60,heat:{gross_sensible:{ratio:2.5},net_sensible:{ratio:1.25}},cool:{gross_sensible:{ratio:null}}};
const states={[id]:{state:'heat',attributes:{hvac_modes:['off','heat']}},
  'sensor.climatecentral_native_telemetry':{state:'recording',attributes:{target:id,shadow:true,enabled:true,periods:{today:row,week:{total:row},month:{total:row}}}}};
c.hass={states};
let html=c._nativeReadout();assert(html.includes('Avfrostning misstänkt')&&html.includes('Matchad aktiv nettovärme')&&html.includes('3,20'));assert(html.includes('Separat telemetri')&&html.includes('1,23')&&html.includes('2,50')&&html.includes('1,25'));
states['sensor.climatecentral_native_telemetry'].attributes.target='climate.other';assert.equal(c._nativeReadout(),'');
states['sensor.climatecentral_native_telemetry'].attributes={target:id,shadow:true,enabled:false};assert.equal(c._nativeReadout(),'');
console.log('PASS: native shadow values separate, device isolation, no disabled placeholder');
