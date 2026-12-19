"""Chromium: scheduler layout, editing, service payloads and preserved draft."""
from pathlib import Path
from playwright.sync_api import sync_playwright
import shutil
ROOT=Path(__file__).resolve().parents[1]
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=shutil.which('chromium') or None,args=['--no-sandbox']);page=browser.new_page(viewport={'width':800,'height':1000})
    page.set_content('<style>body{font-family:Arial;--primary-text-color:#222;--secondary-text-color:#666;--primary-color:#00a4c4;--secondary-background-color:#eee;--card-background-color:#fff}ha-card{display:block}#wrap{width:499px}</style><div id="wrap"><climatecentral-card></climatecentral-card></div>')
    page.add_script_tag(path=str(ROOT/'www/lyfco_12k_duo/climatecentral-card.js'))
    page.evaluate('''()=>{const el=document.querySelector('climatecentral-card');window.calls=[];window.h={states:{'climate.lyfco_12k_duo':{state:'heat',attributes:{hvac_modes:['off','heat','cool'],temperature:20,supported_features:1,min_temp:16,max_temp:30,fan_modes:['low','medium','high'],preset_modes:['sleep','comfort']}},'sensor.climatecentral_lyfco_scheduler':{state:'ready',attributes:{target:'climate.lyfco_12k_duo',ready:true,schedule_enabled:true,rules:[],time_zone:'Europe/Stockholm'}}},callService:async(...a)=>{calls.push(a)}};el.setConfig({entity:'climate.lyfco_12k_duo',language:'sv',allowed_fan_modes:['low','high'],power_entity:'sensor.power'});el.hass=h;}''')
    card=page.locator('climatecentral-card');timer=card.locator('[data-action=sched-open][data-value=timer]');schedule=card.locator('[data-action=sched-open][data-value=schedule]')
    assert timer.bounding_box()['y']==schedule.bounding_box()['y'];assert card.locator('.scheduler-panel').count()==0
    timer.click();card.locator('[data-scheduler-field=hours]').fill('2');card.locator('[data-scheduler-field=minutes]').fill('15');card.locator('[data-action=sched-timer-save]').click()
    assert page.evaluate('calls[0]')==['climatecentral_scheduler','set_timer',{'mode':'off','minutes':135}]
    schedule.click();assert timer.get_attribute('aria-expanded')=='false';card.locator('[data-action=sched-rule-new]').click();card.locator('[data-scheduler-field=time]').fill('08:15');card.locator('[data-scheduler-field=temperature]').fill('21')
    page.evaluate('()=>{document.querySelector("climatecentral-card").hass={...h};}')
    assert card.locator('[data-scheduler-field=temperature]').input_value()=='21'
    card.locator('[data-scheduler-field=fan]').select_option('high');card.locator('[data-action=sched-rule-save]').click()
    assert page.evaluate('calls[1]')==['climatecentral_scheduler','save_rule',{'mode':'heat','time':'08:15','days':[0,1,2,3,4],'enabled':True,'temperature':21,'fan':'high'}]
    schedule.click()
    for w in [499,320,280]:
        page.evaluate('(w)=>document.querySelector("#wrap").style.width=w+"px"',w)
        assert timer.bounding_box()['y']==schedule.bounding_box()['y'];assert card.evaluate('(el)=>{const a=el.shadowRoot.querySelector(".scheduler-grid");return a.scrollWidth<=a.clientWidth+1}')
    page.evaluate("()=>{h.states['sensor.climatecentral_scheduler_preview']={state:'valid',attributes:{native:{...h.states['sensor.climatecentral_lyfco_scheduler'].attributes,owner:'native',generation:'test',legacy_active:false}}};document.querySelector('climatecentral-card').hass={...h};}")
    timer.click()
    card.locator('[data-scheduler-field=hours]').fill('1')
    card.locator('[data-scheduler-field=minutes]').fill('0')
    card.locator('[data-action=sched-timer-save]').click()
    assert page.evaluate('calls[2]')==['climatecentral','set_timer',{'mode':'off','minutes':60}]
    print('PASS: Chromium timer/schema two columns, exclusive panels, timer and rule service payloads, draft survival, 280–499 px')
    browser.close()
