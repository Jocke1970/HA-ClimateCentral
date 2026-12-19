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

const live=states['sensor.climatecentral_native_telemetry'], ts=Date.now()/1000;
const ratio={ts,mode:'heat',reason:'ready',compressor_est:true,gross_sensible_ratio:1.30549,net_sensible_ratio:null};
const header=()=>c._headerRatio(states[id].state,{active:true});
states['sensor.climatecentral_lyfco_net']={state:'ready',attributes:{data:{sample:{ts,mode:'heat',active:true,cop_gross:1.30549}}}};
assert(header().includes('COP brutto 1,31'));
live.attributes={target:id,enabled:true,data:ratio};
ratio.net_sensible_ratio=0.912;
assert(header().includes('COP netto 0,91'));
assert.equal(c._headerRatio('heat',{active:false}),'');
for(const change of [{ts:ts-180},{mode:'cool'},{reason:'defrost'},{compressor_est:false}]){
  live.attributes.data={...ratio,...change};assert.equal(header(),'');
}
live.attributes.data=null;assert.equal(header(),'');
states[id].state='cool';
live.attributes.data={...ratio,mode:'cool',net_sensible_ratio:1.91,net_total_ratio:2.4};
assert(header().includes('EER netto 1,91'));
states[id].attributes.hvac_action='cooling';
c.hass={states};
assert(c.shadowRoot.innerHTML.includes('EER netto 1,91'));
states[id].attributes.hvac_action='idle';c.hass={states};
assert(!c.shadowRoot.innerHTML.includes('EER netto 1,91'));
console.log('PASS: live header basis, legacy gross, stale/idle/defrost suppression');
