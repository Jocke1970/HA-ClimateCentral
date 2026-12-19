ClimateCentral 2026.12.0b12 — historik, omräkning och Premium UI

UPPGRADERING FRÅN b11
1. Ta en HA-backup och kopiera hela /config/packages/lyfco_12k_duo/ inklusive
   CSV-filerna. Anteckna valda hjälparvärden, särskilt reference/measured,
   utomhusgivare, slangkonfiguration och luftflöden.
2. Ersätt exakt dessa fyra befintliga filer:
   /config/packages/lyfco_12k_duo/lyfco_12k_duo_performance.yaml
   /config/packages/lyfco_12k_duo/lyfco_12k_duo_net.yaml
   /config/packages/lyfco_12k_duo/lyfco_12k_duo_csv.yaml
   /config/packages/lyfco_12k_duo/lyfco_csv_writer.py
3. Lägg till två filer:
   /config/packages/lyfco_12k_duo/lyfco_12k_duo_replay.yaml
   /config/packages/lyfco_12k_duo/lyfco_history_replay.py
4. Ersätt /config/www/lyfco_12k_duo/climatecentral-card.js.
   Behåll Lovelace-resursen /local/lyfco_12k_duo/climatecentral-card.js.
   Behåll ditt befintliga ClimateCentral-kort. dynamic_colors: true är standard,
   och kan stängas av i den visuella redigeraren eller med dynamic_colors: false.
   Uppdatera separat kalibreringskort från climatecentral-luftflodeskalibrering.yaml
   i dashboardens Lovelace-konfiguration (INTE i packages).
5. Kör ha core check. Starta om HA endast om kontrollen är grön. Ctrl+F5.
6. Kontrollera input_select.climatecentral_lyfco_airflow_model = reference
   (eller din valda modell) och övriga hjälpare. Aktivera eller behåll
   input_boolean.climatecentral_lyfco_monthly_csv = on för historisk loggning.
   Bekräfta att ny CSV uppdateras efter ett par minutprov.

VAD ÄNDRAS
- Originalperioder lagras som tidigare i telemetry/net data.periods och archives.
  UI summerar avslutade och aktuella delperioder med då gällande modell, en gång.
  combined_periods / combined_comparison är härledda visningsfält och används
  aldrig som grund för en ny ackumulering. Äldre b6-värme kan ingå i driftstatistik,
  medan jämförelsen kräver att respektive arkiv verkligen har jämförelsedata.
- Modellbyte startar en ny intern delperiod, inte en ny synlig totalsumma.
  Aktuell dag/vecka/månad använder matchande kalenderperiod. Gamla totalsummor
  förblir tillgängliga i Totalt och arkiv. Vid modellbyte eller uppstart hoppas
  gränsintervallet över, så att två modeller inte blandas inom ett minutintervall.
- Luftflödesmodell, luftflöden, utomhusgivare och gasolinställningar använder HA:s
  inbyggda återställning av hjälpare (inga initial-värden på dessa). b12 skyddar
  mot temporära värden under uppstart: första provet integreras inte, avvikande
  modell kräver ett ytterligare stabilt prov. Om HA inte kan återställa själva
  hjälparvärdet, välj tidigare värde manuellt; historiken bevaras även då.
- Dynamiska temperaturfärger, COP och besparingsfärger; ingen ändring av styrningen.
- Aktuell utomhusgivare: sensor.climatecentral_lyfco_outdoor_calibration och
  binary_sensor.climatecentral_lyfco_outdoor_valid. Kontrollerar temperaturvärde
  och °C/°F, inte att givaren är fysiskt placerad utomhus.

RÅDATA OCH RETROAKTIV OMRÄKNING
Gamla CSV-filer lämnas orörda. Nya månadsfiler heter:
  lyfco_12k_duo_telemetry_v2_2026-12.csv
  lyfco_12k_duo_telemetry_v2_2027-01.csv
Kolumnerna från b11 behålls och kompletteras med hvac_action, fault_state,
hose_mode, boot och config_ready. Tidsstämpeln är själva provets tid i stället
för automationens körtid. Loggning är fortfarande valbar via befintlig hjälpare.

När anemometern är på plats: ange uppmätta varmluftsflöden och frånluftsflöden
LOW/HIGH, välj measured för aktuell drift. Kontrollera utomhusgivaren och behåll
single_hose om maskinen har en slang. Öppna Jämförande värmeekonomi → Omräknad
historik och tryck Räkna om historik, eller tryck samma knapp i kalibreringskortet.
Omräkning använder alltid de angivna uppmätta flödena, oberoende av live-modellen.
Den körs manuellt och ersätter endast senaste härledda omräkningsrapporten;
originalarkiv, råfiler, el- och drifttidssensorer ändras inte. Rapporten visas i
sensor.climatecentral_lyfco_recalculated_history (data, engine_version, config,
start, slut och täckning), och finns separat för Brutto / Netto och vald period
(Idag, Vecka, Månad, Totalt vid beräkningstillfället). Kör om igen vid behov.

Motorn läser känt b6/b7-format (17 kolumner, ev. utan rubrik), b8–b11-månadsformat
samt v2. Exakta tidsdubbletter räknas en gång; vid överlapp väljs rikare schema,
konflikt inom samma schema utesluts. Ogiltiga rader, luckor >90 s, okända
filformat, andra slangkonfigurationer och gränsintervall vid midnatt rapporteras
eller lämnas utanför. Historiska priser används, inte dagens el-/gasolpris.
Värme ≈ 0,335 × varmluft m³/h × (utblås - insug) °C. Netto = brutto minus
0,335 × frånluft m³/h × (rum - ute) °C. Negativ nettovärme bevaras.
Effekt integreras från minutprov (trapezoid), kostnad enligt intervallets startpris.
Gasol: nominell referens 1500 W, 12,8 kWh/kg, fläktel 10,5 W. Vid netto används
vald gasolverkningsgrad och extra ventilationsförlust som aktuellt scenario.
Direktel: 1500 W referens, 100 % el till värme. Alternativkostnader för exakt
samma beräknade värme i matchade intervall; inte faktisk alternativ körplan.

BEGRÄNSNINGAR
- Äldre CSV kanske inte innehåller utomhustemperatur, korrekt fläktläge eller
  historiskt pris. Ingen rekonstruktion av osparade värden från totalsummor.
  Saknad utomhustemperatur eller ej konfigurerade frånluftsflöden begränsar netto.
- Omräkning är en uppskattning med uppmätta luftflöden, inte ett laboratoriemått.
  Den integrerade elenergin från CSV är inte identisk med faktisk elmätarhistorik.
  El i alla observerade värmeintervall redovisas separat från matchade värmeintervall.
  Misstänkt avfrostning/fel där värmeunderlag saknas utelämnas från matchade
  intervall; faktiska värmeförluster och flöden där är inte verifierade.
- Äldre filer saknar slangkonfiguration. De antas tillhöra ursprunglig single_hose;
  omräkning tillåts endast när den aktuella inställningen är single_hose.
  En fysisk modifiering kräver egen framtida kalibreringsperiod.
- Alla arkiv summeras med respektive ursprungligt antagande; de historiska
  värdena skrivs inte över av omräkningen. Inga artificiella COP-tak.
- HA:s shell_command har en tidsgräns; för stora historikarkiv kan omräkning
  behöva köras separat. Pythonmotorn läser loggarna strömmande och kan även
  köras separat med samma base64-JSON-konfiguration som HA använder.
- Faktisk b11-logg från användarens HA är ännu inte granskad. Lokala tester
  använder syntetiska CSV-data, native Jinja och simulerad HA/Chromium.
  ha core check och praktisk kontroll av återställning/logg/omräkning återstår.

TESTER I PAKETET (kör från uppackad release)
  python3 tests/test_backend.py   (PyYAML, Jinja2)
  python3 tests/test_csv.py
  python3 tests/test_replay.py
  node tests/test_frontend.cjs
  python3 tests/test_layout.py    (Playwright, Chromium, PyYAML)
  node --check www/lyfco_12k_duo/climatecentral-card.js

Oförändrat: timer/veckoschema, Tuya Local, AC-styrning, runtime, kompressorcykler,
experimentell avfrostningsdetektering och filterunderhåll. Tidigare dokumentation
ligger i docs/README-b11.txt (historisk referens, INTE aktuella installationssteg).
