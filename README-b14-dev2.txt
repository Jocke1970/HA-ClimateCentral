ClimateCentral 2026.12.0b14-dev2 — Performance & Calibration Preview
=================================================================
Utvecklingspaket ovanpå fungerande b13. Innehåller dev1-kalendern oförändrad
(så dev1 behöver inte vara installerad) och det sammanfogade JS-kortet.
Ingen komplett b14-release. Inga ändringar i timer, veckoschema, b13:s
värmehistorik, befintliga CSV-filer, styrkommandon eller replay-resultat.

INSTALLATION
1. Ta backup av HA-konfigurationen, paketkatalogen, JS-kortet och HA Storage.
2. Kopiera legacy/custom_components/climatecentral_performance/ och
   legacy/custom_components/climatecentral_history/ till /config/custom_components/.
3. Kopiera de två YAML-filerna under packages/lyfco_12k_duo/ till
   /config/packages/lyfco_12k_duo/. Lämna samtliga övriga b13-filer kvar.
4. Ersätt /config/www/lyfco_12k_duo/climatecentral-card.js med medföljande JS.
5. ha core check; starta om först när kontrollen är grön. Ctrl+F5.
6. Valfritt: använd climatecentral-luftflodeskalibrering.yaml som separat
   manuellt Lovelace entities-kort (INTE i packages). Befintlig huvudkort-YAML
   behöver inte ändras om performance.enabled redan är true.
7. Kontrollera sensor.climatecentral_lyfco_performance_v2 efter nästa minut.
   Normal status före kalibrering: ready (värme med referensflöde), inactive
   (vila), awaiting_calibration (aktiv kyla utan kompletta flöden),
   invalid_sample (otillräcklig/ogiltig telemetri), eller not_applicable.
   Attribut data innehåller beräkningar och calibration för fyra flödespar.
   raw_logging: written/disabled/error/paused. Kalendern behåller sin egen sensor.

MÄTNING
Behåll referensmodellen 190/300 m³/h för värme tills LOW/HIGH är uppmätta.
Värme: återanvänder input_number.climatecentral_lyfco_supply_low/high och
...exhaust_low/high. Kyla: nya ...cool_supply_low/high och
...cool_exhaust_low/high. Alla i m³/h. Noll betyder ej uppmätt. Båda värdena
krävs i respektive par; ett saknat frånluftspar blockerar endast netto.
När båda värme-tilluftsflöden är uppmätta kan befintlig airflow_model ändras
till measured. Gör det först efter att värdena är inmatade. Den gamla motorn
arkiverar vid modellbyte enligt b13. Kyla använder endast uppmätta flöden;
värmeflödet återanvänds aldrig som kylflöde. Kylans preliminära effektgräns
är 300 W (helper 0 eller ogiltig inställning <100 W); giltig justering 100–2000 W.
Avfuktning/fan_only/off får ingen falsk COP/EER. Okänt fel/omstart blockeras.
B13 kan markera startspärr när dess värmemodell är ofullständig; dev2 avstår
då även från kylberäkning. Använd reference tills värmeflödena är kompletta.

RF (RELATIV LUFTFUKTIGHET)
De fyra input_text.climatecentral_lyfco_rh_{inlet,outlet,room,outdoor}_entity
är frivilliga. Ange exakta sensor-ID:n med enheten %, placerade där respektive
temperatur mäts. RF äldre än 15 min enligt HA last_reported/last_updated används
inte. Endast sensibel kyla om RF saknas. Total EER brutto kräver insug+utblås;
total netto med en slang kräver dessutom rum+utomhus. RF/temperatur ska vara
representativa för samma luftström och mättillfälle. Oförenlig RF avvisas.
Total beräkning: fuktig lufts entalpi vid antaget lufttryck 101325 Pa,
utloppsvolym omräknad med uppskattad torr luftdensitet. Sensibel standardmodell
0,335 W/(m³/h·K); latent komponent från psykrometrisk massbalans (liten skillnad
mellan standardmodellens sensibla effekt och entalpimodellens sensibla effekt).
EER i W/W. Netto uppskattar ersättningsluft = frånluft vid en slang; vid två
slangar antas balans. Faktiskt läckage och massflöden är inte mätta. Ingen
ventilation får stängas för att förbättra siffrorna, särskilt vid gasoldrift.
Värden är ögonblicksestimat, inte certifierad COP/EER. B13:s ursprungliga
värmeberäkning finns fortfarande kvar; dev2-värden visas parallellt i värme.
Temperatur och effekt kommer från b13:s telemetri; dev2 kontrollerar dess
ålder, aktuellt läge/fläkt, felstatus och rapporterad aktivitet, men validerar
inte separat åldern på varje underliggande temperatur- och effektsensor.

RÅDATA OCH HISTORIK
Om befintlig månatlig CSV-loggning är på skrivs ett kompletterande JSONL-spår:
lyfco_12k_duo_performance_v3_YYYY-MM.jsonl i paketkatalogen. Innehåller
mätvärden, aktuell konfiguration (inklusive RF och flöden) och estimat per
telemetriprov. Det är inte en ersättning för v1/v2 CSV, som fortsätter som
förut. Kalendern använder fortfarande ursprunglig bruttohistorik från CSV.
Dev2 läser inte JSONL för dygnsbokslut ännu. Inga nya period-COP/EER-värden.
Gamla omräkningsknappen i ClimateCentral-kortet är blockerad när dev2-sensorn
finns. Använd INTE den gamla input_button.climatecentral_lyfco_recalculate
via utvecklarverktyg eller andra kort innan installationsgränser stöds i dev3:
nytt luftflöde efter XPS/kallrasskydd ska inte okritiskt appliceras bakåt.
Gamla omräkningsresultat bevaras. Milestones i dev1 är fortfarande datum,
inte klockslag eller automatiska installationsgränser.

UI
Kylvyn visar EER brutto/netto (sensibel/total) där giltiga värden finns.
Värmevyn behåller befintliga värmevärden och har en märkt dev2-preview.
Avfrostning: antal idag i headern, orange Misstänkt avfrostning vid kandidat.
Ingen ändring av själva experimentella detektorn.

TEST OCH ROLLBACK
Lokala Python-/JS-tester, äldre b13-regressioner och Chromium-mocktest.
Inte körd mot verklig HA Core/Tuya. Kör alltid ha core check på enheten.
Rollback: ta bort endast lyfco_12k_duo_performance_v2.yaml och
custom_components/climatecentral_performance/, återställ dev1 JS,
starta om. Behåll loggar och dev1. För rollback till b13, se dev1 README.
