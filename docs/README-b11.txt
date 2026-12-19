ClimateCentral 2026.12.0b11 — luftflödeskalibrering och brutto/netto

UPPGRADERING FRÅN b10
1. Säkerhetskopiera befintliga packages och JS. Ersätt endast:
   /config/packages/lyfco_12k_duo/lyfco_12k_duo_performance.yaml
   /config/www/lyfco_12k_duo/climatecentral-card.js
2. Lägg till:
   /config/packages/lyfco_12k_duo/lyfco_12k_duo_net.yaml
3. Behåll befintliga övriga packagefiler, CSV, resursadress och kortkonfiguration.
   Valfritt: lägg net_entity: sensor.climatecentral_lyfco_net under performance:
   i kortets YAML (automatisk standard för climate.lyfco_12k_duo).
4. Kör ha core check, starta om HA om godkänt, ladda om webbläsaren Ctrl+F5.
5. Lägg vid behov till ett separat manuellt Lovelace-kort från
   climatecentral-luftflodeskalibrering.yaml. INTE i packages.

FÖRE MÄTNING
Behåll airflow_model: reference via input_select.climatecentral_lyfco_airflow_model.
Lämna hose_mode: single_hose. Varmlufts- och frånluftshjälpare är 0 vid första
installation (0 = ej uppmätt). Ange riktig utomhusgivare i befintliga
input_text.climatecentral_lyfco_outdoor_entity; måste vara sensor med °C/°F.
Netto visas inte innan båda frånluftsflöden är >0 och temperaturdata finns.
Brutto fungerar som tidigare. Befintliga bruttoperioder bevaras för samma modell.

NÄR MÄTAREN KOMMER
- Mät varmluftsutblåset LOW/HIGH och frånluftsutblåset LOW/HIGH separat under
  stabil värmedrift. Avstå från att blockera öppningar och från permanenta ingrepp.
- Mät medelhastighet över flera representativa punkter i effektiv fri tvärsnittsarea,
  inte bara högsta punkthastigheten. Q (m³/h) ≈ v_medel (m/s) × A (m²) × 3600.
  Galler, virvel, läckage och mätarens egen blockering påverkar resultatet.
- Ange varmluft i supply_low / supply_high, frånluft i exhaust_low / exhaust_high
  (alla input_number.climatecentral_lyfco_*). Byt först därefter airflow_model
  till measured. Inga permanenta YAML-ändringar behövs.
- Byt inte hose_mode till dual_hose om maskinen har en slang. Dual_hose är en
  hypotetiskt balanserad modell med noll extra infiltration, inte en garanti.
- Ändrade konfigurationsvärden startar ny nettoperiod; föregående nettoperiod
  sparas i sensor.climatecentral_lyfco_net attribut data.archives. Ändring av
  varmluftsmodell arkiverar dessutom brutto enligt b8. Skriv inte över gamla CSV.

BERÄKNINGAR OCH BEGRÄNSNINGAR
Brutto (W) ≈ 0,335 × varmluftsflöde (m³/h) × (utblås - insug) (°C).
Extra sensibel ventilation (W) ≈ 0,335 × frånluft (m³/h) × (rum - ute) (°C).
Netto = brutto - extra ventilation. Negativ nettovärme bevaras.
En slang antas ersätta hela frånluftsflödet med uteluft. Ingen modellering av
värmeåtervinning, befintlig mekanisk ventilation, luftfuktighet eller slang-/höljesförlust.
Under 25 W antas frånluften stå still och värmeproduktionen vara 0. Vid högre
förbrukning antas det konfigurerade frånluftsflödet för aktuellt fläktläge.
Dessa antaganden gäller även misstänkt avfrostning; verkligt luftflöde under
avfrostning är inte verifierat. Bruttovärmen är samma preliminära modell som b10;
aktiv avfrostning kan ge fel värmeestimat. Ogiltiga intervall lämnas utanför.
Netto-COP är därför inte ett komplett dygns- eller laboratoriemått.
Intervall integreras med trapezmetod mellan minutprov i värmeläge. Start/omstart,
glapp >90 s, fläktbyte och saknade underlag räknas inte. Kalendergränsens intervall
utelämnas från den nya delperioden; totalen behåller giltiga intervall.
Giltig tid visas i relation till observerade sammanhängande värmeintervall;
strömavbrott och glapp ingår inte i nämnaren. El under giltig termostatvila räknas.
Gasol: nominell avgiven effekt 1500 W, fläkt 10,5 W, 12,8 kWh/kg. Extra
ventilationsförlust är en separat effektuppskattning (standard 0 W, ej bedömd).
Gasolhjälparens verkningsgrad 0 betyder nominellt antagande 100 %, inte mätvärde.
Nettovärmeeffekt gasol = 1500 W - extra ventilationsförlust. Drifttid = nettovärme /
nettoeffekt. Bränsleenergi = 1,5 kW × drifttid / verkningsgrad.
Gasolens fläktel ingår i kostnaden, inte som avgiven värme. Ingen ventilation får
minskas för att få bättre ekonomi. Direktelement antas ge hela sin eleffekt som värme.
Bruttofliken behåller b10:s jämförelseantaganden; gasolhjälparna gäller nettofliken.
Prisjämförelsen använder matchade intervall där båda priser finns, inklusive
negativa nettovärmeintervall som signerade prisviktade ekvivalenter. Alternativens
kostnad är teoretisk, inte en faktisk körplan; visas inte vid nettovärme <=0.
Nettoperioder ackumuleras i HA:s triggerbaserade sensors attribut (inte ny CSV).
Ingen historisk nettoberäkning av tidigare b10-data. Timer, schema, avfrostnings-
algoritm, filter och felhistorik är oförändrade. Inga nya AC-styrkommandon.

TEST: Python/Jinja-simulering, JS-syntax, simulerad frontend och CSV-regression.
HA core check och praktisk verifiering på installationen återstår.

--- Tidigare b10-dokumentation ---
ClimateCentral 2026.12.0b10 — verifierad felkod Ft

UPPGRADERING FRÅN b9 (ENDAST FRONTEND)
1. Säkerhetskopiera och ersätt /config/www/lyfco_12k_duo/climatecentral-card.js.
2. Behåll befintlig Lovelace-konfiguration och resursadress. Kontrollera att
   fault_entity: binary_sensor.lyfco_12k_duo_problem redan finns i kortet.
3. Ladda om webbläsaren (Ctrl+F5). Ingen HA-omstart eller ändring av packages.

NYTT I b10
- Felstatus har företräde framför estimerad aktivitet i headern, även när
  kontrollkortet och diagnostiken är stängda.
- För Lyfcos konfigurerade problem-entitet avkodas verifierad flagga 4 som
  Ft – Full vattentank. Övriga flaggor är okända; kombinationer visar även
  okänd restflagga. Ingen mappning av E0, E1 eller E2 har antagits.
- Diagnostiken visar råkod, problem-entitetens senaste statusändring och
  tömningsråd för Ft. Statusändringen är inte nödvändigtvis tidpunkten då
  en enskild felflagga ändrades. Vid off/0 återgår kortet till normal status.
- Aktuellt COP-estimat i kortet utelämnas vid aktiv felstatus. Backendens
  historik och beräkningar är oförändrade. Felhistorik, notiser och särskild
  klassificering av felstopp i backend ingår inte i denna release.
- Svenska och engelska. Ingen automatisk styrning eller återställning.
- Node-syntax, simulerade frontendtester, backend- och CSV-regressionstester
  godkända. Verifiering i verklig HA-installation återstår.

--- Tidigare b9-dokumentation ---
ClimateCentral 2026.12.0b9 — kompakt kontrollkort och gemensam analys-expander

UPPGRADERING FRÅN b8 (ENDAST FRONTEND)
1. Säkerhetskopiera befintlig /config/www/lyfco_12k_duo/climatecentral-card.js.
2. Ersätt den med www/lyfco_12k_duo/climatecentral-card.js från detta paket.
   Behåll resursen /local/lyfco_12k_duo/climatecentral-card.js (module).
3. Lägg till/ändra följande på toppnivån i ditt befintliga Lovelace-kort:
   expanded: true
   compact_mode: true
   show_analytics_default: false
   show_analytics_summary: true
   Sätt show_analytics_summary: false om du endast vill se kontrollknappar och
   expanderraden. expanded: false behåller tidigare header-only-läge vid start.
   Alla val finns även i kortets visuella redigerare under Visning vid start.
4. Ladda om webbläsaren (Ctrl+F5). HA-omstart krävs normalt inte.
   Ingen ändring av befintliga packages, entiteter, luftflödesmodell, statistik
   eller CSV. Kopiera INTE paketfilerna vid uppgradering från b8; de är identiska.

NYTT I b9
- Lägre kontrollknappar och tätare avstånd; Swing och Program delar rad om
  kortets inre bredd är minst 390 px och båda grupperna har högst två val.
- Gemensam Visa/Dölj diagnostik och statistik. Alla nio analyssektioner finns
  kvar. Deras interna expanderlägen bevaras under kortets livstid, även när
  huvudkortet stängs eller HA skickar nya mätvärden.
- Valbar sammanfattning på expanderraden: giltigt aktuellt COP, dagens drifttid,
  estimerad värmekostnad och eventuella filter-/avfrostningsindikeringar.
- Ingen ny styrlogik. LOW/HIGH, temperatur, driftläge, swing, program och
  huvudströmsregler är oförändrade. Timer och veckoschema är ej införda.
- Testat med Node, simulerad HA i Chromium (499, 320, 280 px kortbredd),
  samt b8-backendens och CSV:s regressionstester. Verklig HA-layout återstår.
  Valfritt webbläsartest: python tests/test_layout.py (Playwright, Chromium, PyYAML).

NYINSTALLATION / UPPGRADERING FRÅN ÄLDRE VERSIONER
Se b8-instruktionerna nedan. Använd b9:s JS-fil och Lovelace-inställningar ovan.
Paketets backendfiler är oförändrade från b8.

--- Tidigare b8-dokumentation ---
ClimateCentral 2026.12.0b8 — LOW/HIGH, luftflödesmodeller, filter, experimentell avfrostning

UPPGRADERING FRÅN b7
1. Ta backup av HA, kortets YAML, befintliga paket och CSV. Om du vill bevara en
   separat kopia av b7-statistiken, spara attributet data från
   sensor.climatecentral_lyfco_telemetry före uppgradering.
2. Kopiera innehållet i packages/lyfco_12k_duo/ till /config/packages/lyfco_12k_duo/.
   Ersätt befintliga YAML med samma namn. Behåll alla tidigare loggfiler. Kopiera
   även lyfco_csv_writer.py. Runtime-paketet är oförändrat. Inga dubletter.
3. Ersätt /config/www/lyfco_12k_duo/climatecentral-card.js. Resursen är fortfarande
   /local/lyfco_12k_duo/climatecentral-card.js (module), utan versionssuffix.
4. Kör ha core check, starta om HA om kontrollen är godkänd. Kontrollera de nya
   sensorerna och ladda om webbläsaren. Detta paket har inte körts i din HA-instans.
5. Använd climatecentral-lyfco.yaml som komplett Lovelace-kortkonfiguration eller
   lägg till allowed_fan_modes, maintenance och defrost i ditt befintliga kort.
   Lovelace-YAML ska INTE placeras i /config/packages. Behåll egna entity-ID:n.
6. Sätt input_boolean.climatecentral_lyfco_monthly_csv till on om du vill fortsätta
   logga. Gamla notify.lyfco_12k_duo_telemetry behövs inte av b8. Gamla filen bevaras.

LUFTFLÖDESMODELLER
input_select.climatecentral_lyfco_airflow_model (lokal HA-hjälpare):
  assumed: LOW 250, HIGH 400 m³/h, standard vid nyinstallation
  reference: LOW 190, HIGH 300 m³/h, teoretisk referensjustering, ej mätning
  measured (b8): fyll i BÅDA värdena i variabeln measured i performance-YAML först. I b11 ersatt av HA-hjälpare.
    I levererat skick är värdena null och momentan värme/COP visas inte i aktiv drift.
Ingen COP-begränsning. COP = 0,335 * luftflöde * delta T / eleffekt. Bruttoestimat;
ventilationsförluster och eventuell negativ värme under avfrostning ingår inte.
Fläktlägesbyte bryter integrationsintervallet. MEDIUM avvisas i kortet och ger inget
aktivt COP i Lyfco-backend. Kortet är generiskt utan allowed_fan_modes.
Vid första b8-provet och varje byte av modell, flöden eller effektgräns arkiveras
befintliga värme- och jämförelsetotaler till data.archives på telemetry-sensorn.
Ny jämförelse börjar från noll; tidigare historik räknas inte om. Arkivet bevaras
via HA:s återställning av triggerbaserad sensor; backup rekommenderas. Rullande COP
startar om. Kompressorstatistikens tids-/startvärden fortsätter, COP-aggregat för
korta/långa körningar och tidigare cykel-COP återställs vid modellbyte; tidigare
cykel-COP finns endast i HA:s historik om Recorder sparat den.
Värmeekonomin jämför matchad värmeproduktion och intervallens nettopriser. Nytt:
procentbesparing mot gasol och direktel, kostnadsordning. Gasol: 1500 W, 10,5 W
fläktel, 12,8 kWh/kg (bruttoantagande). Ingen ändring av extern energi/kostnad.

UTOMHUSTEMPERATUR
Ange exakt ID för din utomhusgivare i input_text.climatecentral_lyfco_outdoor_entity
(t.ex. via Utvecklarverktyg > Åtgärder, input_text.set_value). Tomt/okänt ger null.
Endast sensor.* med °C/°F. Kortet använder backendens värde eller separat valfri
outdoor_temperature_entity. Ingen automatisk gissning av utomhusgivare.

FILTER
sensor.climatecentral_lyfco_filter, binary_sensor.climatecentral_lyfco_filter_due.
Estimerad fläktdrift utifrån effekt >=25 W i heat/cool/dry/fan_only. Samplar var 15 s;
endast sammanhängande observerad fläkttid. Inte en verklig fan-status. 100 h är
valt serviceintervall (inte tillverkarens krav); 80 % varning, 14 kalenderdagar
rekommenderad kontroll. input_number.climatecentral_lyfco_filter_limit kan ändras
under drift, initial 100 återställs vid HA-start; ändra initial i YAML för varaktig
annan gräns. Filter rengjort-knappen återställer endast räknaren, efter bekräftelse.
Ingen automatiserad AC-styrning eller avstängning. Räknarstart = första provet
om inget tidigare reset finns; motsvarar inte verifierad tidigare rengöring.

AVFROSTNING (EXPERIMENTELL)
sensor.climatecentral_lyfco_defrost, data.event, data.last, data.day och data.total.
Minutprov: varm baslinje, fall i utblås >=5 °C, intern temperatur >=2 °C och
minskning i delta T >=5 °C. Kräver bibehållet heat/fläktläge, observerad hög effekt
och två återhämtade prov inom 15 min för att räkna en misstänkt händelse.
Ofullständiga kandidater, mätluckor och omstart bryter detekteringen. Räknad tid
är det observerade kandidatintervallet, inte exakt fysisk avfrostningstid.
Elektrisk energi skattas från minutprov och räknas inte om eller läggs till övrig
elstatistik. Heuristiken ändrar inte COP-beräkningen eller maskinens styrning.
Kan ge falska positiva/negativa. Kalibrering mot riktiga händelser återstår.

CSV
Ny valfri loggning med shell_command och lokal Python 3 (standardbibliotek).
input_boolean.climatecentral_lyfco_monthly_csv ska aktiveras för loggning.
/config/packages/lyfco_12k_duo/lyfco_12k_duo_telemetry_YYYY-MM.csv
Automatisk header och månadsbyte enligt provets lokala datum. Befintlig b7-logg
lyfco_12k_duo_telemetry.csv ändras inte. CSV omfattar modell, luftflöde, utomhus,
filter och senaste avfrostningsstatus (kan ligga ett prov efter p.g.a. automation).
Inga extra filer i /config-root. Inga nätverksanrop eller DP-skrivningar.
Kontrollera att decemberfilen skapas efter aktivering. Vid fel kontrollera HA-logg
för shell_command. Befintlig File-integration kan lämnas kvar, skriver inte via b8.

TESTER
python tests/test_backend.py (PyYAML/Jinja2), python tests/test_csv.py,
node --check www/lyfco_12k_duo/climatecentral-card.js, node tests/test_frontend.cjs.
Lokala syntaktiska och simulerade tester godkända. Full HA-validering och verklig
maskin-/UI-testning återstår. Timer, veckoschema och Tuya-profil lämnas oförändrade.
