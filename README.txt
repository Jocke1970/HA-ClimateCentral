ClimateCentral 2026.12.0b13 — Timer & Scheduler (beta)

UPPGRADERING FRÅN b12
1. Ta backup på HA, inklusive /config/packages/lyfco_12k_duo och CSV-filer.
2. Kopiera den nya katalogen legacy/custom_components/climatecentral_scheduler/ till
   /config/custom_components/climatecentral_scheduler/ (samtliga filer).
3. Lägg till packages/lyfco_12k_duo/lyfco_12k_duo_scheduler.yaml under
   /config/packages/lyfco_12k_duo/. Befintliga paketfiler behöver inte ersättas.
   Den innehåller climate.lyfco_12k_duo, binary_sensor.lyfco_12k_duo_problem,
   LOW/HIGH och återhämtningsgränser. Konfigurationen stödjer en enhet i b13.
   Har du extern huvudström kan du även konfigurera main_power_entity där.
4. Ersätt /config/www/lyfco_12k_duo/climatecentral-card.js. Samma resurs-URL
   /local/lyfco_12k_duo/climatecentral-card.js (inget versionssuffix).
5. Behåll befintlig Lovelace-konfiguration. För Lyfco visas scheduler automatiskt
   när statusentiteten finns och dess target matchar kortets climate-entitet.
   Valfritt/explicit i kortets YAML (INTE i packages):
       scheduler:
         enabled: true
         status_entity: sensor.climatecentral_lyfco_scheduler
   enabled: false döljer funktionerna i detta kort, men stoppar INTE backend.
6. Kör ha core check. Starta om HA endast vid grön kontroll. Ctrl+F5.
   Kontrollera att sensor.climatecentral_lyfco_scheduler = ready, att attributet
   target är rätt och att regler/timer initialt är tomma vid första installation.
   Om kortets Timer/Schema saknas, kontrollera HA-loggar och denna statusentitet.
   Kalibreringskortet och alla b12-inställningar är oförändrade.

FUNKTION
- Lokal engångstimer med absolut sluttid: 1 min–24 h, stoppa eller välj driftläge
  vid start (befintliga temperatur-/fläktinställningar bevaras om enheten gör det).
  Ny timer ersätter aktiv timer. Avbryt påverkar inte klimatläget.
- Veckoschema: högst 32 poster, tid i HA:s tidszon, valfria veckodagar, driftläge,
  vid stöd måltemperatur, fläkt och program. Redigera, pausa, radera en post;
  global paus påverkar endast veckoschemat. Allt initialt kollapsat i UI, två
  kolumner. Öppna Timer eller Schema i full kortbredd. Nedräkningen publiceras
  var tionde sekund och är därför inte en sekundexakt klocka i UI.
- Behörighet: ändringsåtgärder registreras som HA admin-services. Manuella
  klimatkommandon fungerar som tidigare. En manuell ändring avbryter inte timer
  eller framtida schema; avbryt/pausa explicit om så önskas.
- Inga Tuya Cloud-anrop och inga okända DP-skrivningar. Endast HA climate-åtgärder.
  Inbyggd maskintimer och Smart Life-schema läses/synkas inte; undvik parallell
  användning. Timer/schemaposter körs även om dashboarden stängs.
- Beständig JSON: /config/.storage/climatecentral_scheduler.climate_lyfco_12k_duo.json.
  Atomisk skrivning och validering vid läsning, separat från energihistoriken.
  Ingen enhet startas vid installation; endast explicita timer-/schemaposter kan
  verkställas. En reserverad körning sparas före kommandot. Vid avbrott mellan
  reservation och bekräftelse visas ej bekräftad, ingen blind omkörning.
- Om HA är nere: ingen styrning möjlig. Normal kontroll var 10 s; vid återkomst
  körs veckopost högst 60 s sen, starttimer högst 60 s sen och stopptimer högst
  300 s sen (konfigurerbara gränser i paketet). Äldre timer markeras utgången;
  äldre veckoposter hoppas över till nästa schematid. Vid samma tick: stopp
  före start, därefter timer före schema, därefter senaste händelsen, sedan ID.
  Sommartid: obefintlig lokal tid hoppas över, dubblerad hösttid körs högst en gång.
- Start kräver tillgänglig klimatenhet, rapporterad fault off och (om konfigurerad)
  huvudström on. Stopp kan skickas vid aktivt fel om klimatenheten är tillgänglig.
  Inga automatiska omförsök vid otillgänglighet, fel eller utebliven bekräftelse.
  Driftläge kontrolleras först, sedan valfria attribut. Bekräftelse betyder HA:s
  rapporterade tillstånd, inte en oberoende fysisk kompressorsignal. Vid delvis
  genomfört kommando sker ingen automatisk rollback. Maskinens egna skydd gäller.
  Paus/avbryt kan inte återkalla redan skickade kommandon. Inga ändringar av
  kompressorns startfördröjning eller strömstyrning görs i b13.
- Senaste händelse och 10 senaste utfall sparas i statusentitetens attribut.
  Okänd eller aktiv fault blockeras även om en schemalagd åtgärd bara ändrar
  temperatur/fläkt/program. Ändringsfel redovisas i UI; saknas status kan HA-loggen
  ge förklaring. Vid lagringsfel avaktiveras motorn fram till omstart.

PRAKTISK KONTROLL (i HA, återstår)
1. Kontrollera status ready, tom timer och tomt schema.
2. Skapa timer på 2 min, avbryt den. Bekräfta att klimatenheten inte ändras.
3. När Lyfco går i värme, skapa en stopp-timer på 1–2 min och följ maskinen.
4. Skapa en framtida schemapost med läge och valfria inställningar, pausa och
   aktivera posten. Verifiera nästa händelse. Radera testpost efter test.
5. Starta om HA med timer/post i framtiden; bekräfta att de återställs och
   verkställs högst en gång när de ska. Testa inte genom att framkalla maskinfel.
6. Kontrollera att CSV, reference-inställning och värmeekonomi fortsätter.

TESTNING LOKALT
- tests/test_scheduler.py: faktisk JSON-persistens och ren Python-regelmotor;
  HA-serviceadapter körd med mockad HA och schemaimporter, inte HA Core.
- tests/test_scheduler_ui.py: Chromium, verkliga klick/inmatningar och mockade
  HA-services, responsivt 280–499 px.
- Befintliga b12-tester för frontend, layout, backend, CSV och replay.
- Ingen faktisk Home Assistant Core-installation eller fysisk Lyfco i testmiljön.
  ha core check och maskintest återstår. Detta är första beta med aktiv styrning.

Rollback: pausa schema och avbryt timer; ta bort det nya YAML-paketet, återställ
b12 JS-filen och starta om HA. Lämna JSON-filen för eventuell senare användning;
vid återinstallation kan sparade schemaposter återkomma, kontrollera dem först.
B12:s energiberäkningar, EER (planerad b14), CSV och historik är inte ändrade.
