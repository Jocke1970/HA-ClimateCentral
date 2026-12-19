"""Optional browser layout test using Chromium + Playwright (mock HA shell)."""
from pathlib import Path
from playwright.sync_api import sync_playwright
import yaml
import time
import shutil
ROOT = Path(__file__).resolve().parents[1]
config = yaml.safe_load((ROOT/'climatecentral-lyfco.yaml').read_text())
now = int(time.time())
state = {'climate.lyfco_12k_duo':{'state':'heat','attributes':{'hvac_modes':['off','cool','dry','fan_only','heat'],'temperature':20,'current_temperature':20,'supported_features':1,'fan_modes':['low','medium','high'],'fan_mode':'high','swing_modes':['off','on'],'swing_mode':'off','preset_modes':['sleep','comfort'],'preset_mode':'comfort'}},'sensor.tvoc_temperatur':{'state':'20.1','attributes':{'unit_of_measurement':'°C'}},'sensor.lyfco_12k_insugsluft':{'state':'13','attributes':{'unit_of_measurement':'°C'}},'sensor.lyfco_12k_utblas':{'state':'35','attributes':{'unit_of_measurement':'°C'}},'sensor.lyfco_12k_duo_power':{'state':'850','attributes':{'unit_of_measurement':'W'}},'sensor.climatecentral_lyfco_runtime_daily':{'state':'4.3','attributes':{'unit_of_measurement':'h'}},'sensor.nordpool_kwh_se3_sek_2_10_025':{'state':'1.95','attributes':{'unit_of_measurement':'SEK/kWh'}},'sensor.climatecentral_lyfco_telemetry':{'state':str(now),'attributes':{'data':{'sample':{'ts':now,'model':'reference','flows':{'low':190,'high':300}}}}}}
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=shutil.which('chromium') or None,args=['--no-sandbox'])
    page=browser.new_page(viewport={'width':800,'height':1200})
    page.set_content('''<style>body{font-family:Arial;--primary-text-color:#222;--secondary-text-color:#666;--primary-color:#00a4c4;--secondary-background-color:#eee} #wrap{width:499px} </style><div id="wrap"><climatecentral-card></climatecentral-card></div>''')
    page.add_script_tag(content="customElements.define('ha-card',class extends HTMLElement{connectedCallback(){this.style.display='block';this.style.border='1px solid #ccc';this.style.borderRadius='12px'}});customElements.define('ha-icon',class extends HTMLElement{connectedCallback(){this.style.display='inline-block';this.style.width='var(--mdc-icon-size,21px)';this.style.height='var(--mdc-icon-size,21px)';this.style.background='#aaa';this.style.borderRadius='50%'}});")
    page.add_script_tag(path=str(ROOT/'www/lyfco_12k_duo/climatecentral-card.js'))
    page.evaluate('([c,s])=>{const el=document.querySelector("climatecentral-card");el.setConfig(c);el.hass={states:s,callService(){throw Error("Unexpected service call")}}}',[config,state])
    card=page.locator('climatecentral-card')
    assert card.locator('[data-action=analytics]').count()==1
    assert card.locator('.analytics-panel').count()==0
    height=card.bounding_box()['height']
    assert height<460,height
    assert card.locator('.control-swing').bounding_box()['y']==card.locator('.control-preset').bounding_box()['y']
    card.locator('[data-action=analytics]').click()
    assert card.locator('.analytics-panel').count()==1
    assert card.bounding_box()['height']>height
    card.locator('[data-action=performance]').click()
    card.locator('[data-action=analytics]').click()
    card.locator('[data-action=analytics]').click()
    assert card.locator('[data-action=performance]').get_attribute('aria-expanded')=='true'
    card.locator('[data-action=analytics]').click()
    for width in [320,280]:
        page.evaluate('(w)=>document.querySelector("#wrap").style.width=w+"px"',width)
        assert card.locator('.control-preset').bounding_box()['y']>card.locator('.control-swing').bounding_box()['y']
        assert card.evaluate('(el)=>{const a=el.shadowRoot.querySelector(".controls");return a.scrollWidth<=a.clientWidth+1}')
    print(f'PASS: Chromium mock HA layout, compact height {height:.0f}px at 499px, stacked at 320/280px, real click toggles')
    state[config['fault_entity']]={'state':'off','attributes':{'fault_code':0}}
    state['sensor.climatecentral_lyfco_net']={'state':'ready','attributes':{'data':{'sample':{
        'ts':now,'mode':'heat','active':True,'cop_gross':1.30549}}}}
    card.evaluate('(el,s)=>el.hass={states:s}',state)
    assert card.locator('.cc-ratio').inner_text()=='COP brutto 1,31'
    for width in [499,320,280]:
        page.evaluate('(w)=>document.querySelector("#wrap").style.width=w+"px"',width)
        assert card.locator('.head').evaluate('(h)=>h.scrollWidth<=h.clientWidth+1')
        assert card.locator('.cc-ratio').bounding_box()['x']+card.locator('.cc-ratio').bounding_box()['width']<=card.locator('.head-temp').bounding_box()['x']
    browser.close()
