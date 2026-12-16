ClimateCentral 2026.12.0b14-dev3 — Field Calibration & Historical Analysis
=======================================================================
Additivt utvecklingspaket ovanpå fungerande b13. Innehåller dev1/dev2, inte
hela b13. Läs detta först; äldre README beskriver äldre utvecklingssteg.

INSTALLATION
1. Ta backup av HA, paketkatalogen, JS och .storage. Spara råloggarna.
2. Kopiera båda custom_components-mapparna till /config/custom_components/.
3. Kopiera två package-YAML och lyfco_field_profile.json till
   /config/packages/lyfco_12k_duo/. Lämna samtliga andra b13-filer kvar.
4. Ersätt /config/www/lyfco_12k_duo/climatecentral-card.js.
5. ha core check; om grönt, starta om HA och Ctrl+F5.
6. Behåll gamla airflow_model och hjälparvärden, normalt reference.
   Field V1 används parallellt, inte som en ändring av den gamla modellen.
7. Se sensor.climatecentral_lyfco_performance_v2 (data.model, quality,
   supply_m3h, exhaust_m3h, gross/net_sensible_ratio) efter nästa minut.
   Field V1 kräver värmeläge, single_hose, rätt tidsintervall, giltig telemetri.
   I kalendern: Original / Field brutto / Field netto. Första uppdateringen
   vid HA-start, därefter var femte minut. Aktivera befintlig CSV-loggning.
8. Lägg inte Lovelace-YAML eller testfiler i packages.

PROFIL
lyfco_field_profile.json: 340/375 m³/h tilluft, 230/340 frånluft LOW/HIGH.
Uppskattat: 75 % fri gallerarea, huvöppningens geometriska area, stickprov.
Gäller från 2026-12-15 21:00 +01:00 (ungefärlig installationsgräns).
Ändra JSON vid behov, ta backup och starta om HA efter ändring. Ändra
valid_until (offset-aware ISO timestamp) FÖRE byte av fysisk installation;
profilen ska inte användas för en annan slang/huv/geometri. Historikmotorn
läser filen vid beräkning; live läser vid start. Ingen automatisk ny profil
vid tillägg av milestone. Ändringar av flöden räknar om Field-vyn för hela
profilens angivna giltighetsintervall, inte äldre originalvärden. Spara gamla
profil- och resultatfiler manuellt om olika revisionsresultat ska bevaras.

KALENDER / HISTORIK
Original: gamla loggade värmevärden. Field brutto/netto: endast intervall
helt inom giltighetsperioden; samma fläktläge, värmedrift, högst 90 s mellan
prover. Kända fel, avfrostning och annan slangkonfiguration utesluts.
Äldre CSV utan metadata för slang/fel kan användas inom det angivna
installationsintervallet; antagandet räknas i diagnostics.
Vila med låg effekt antas ha noll avgiven värme och inget forcerat utflöde.
Netto approximerar frånluft = ersättningsluft ute. Saknad ute-/rumstemp
blockerar aktiv nettoberäkning. Signed netto/COP; negativ nettovärme ger
noll motsvarande inköpt värme i kostnadsjämförelsen men elen räknas ändå.
Period-COP = summa värme / summa matchad el. All loggad el/kostnad visas
separat från jämförelsens matchade el/kostnad. CSV-integrerad el är estimat,
inte elmätarens dygnsavläsning. Gasoljämförelsen i kalendern använder
loggat gaspris per kWh, nominellt 1500 W, 10,5 W fläkt; ingen ytterligare
korrigering för gasolverkningsgrad eller ventilation i denna vy.
Original-CSV och JSONL lämnas orörda. Härledda månadsfiler med dygn och total:
lyfco_12k_duo_daily_YYYY-MM.json (original) och
lyfco_12k_duo_field_v1_YYYY-MM.json (Field, om giltig bruttodata finns).
Kalendern läser råloggar, inte arkivfilen som fallback; behåll råloggarna.
Den äldre replay-knappen är fortsatt blockerad. Använd inte gamla replay-
servicen manuellt. Timer, schema och gamla ackumulatorer är orörda.

MILESTONES
Tre föreslagna startnoteringar läggs till en gång (befintliga med samma
kategori/datum bevaras). Klockslag valfritt; okänt lämnas tomt. XPS 15 dec
ca 21:00 är beräkningsgränsen i profilfilen, inte en automatisk effekt av
milestone-redigering. Kalendern visar 24 h före/efter XPS inom vald period:
medeleffekt, observerad värmelägestid, driftandel, ute samt rum-insug.
Inte vädernormaliserat; saknade perioder fylls ej. 7/30 dagar och godtyckliga
milestones för jämförelsen återstår.

BEGRÄNSNINGAR
Field-vyn och nya prestandapreview använder nya profilen. Äldre värmekostnads-
sektioner, huvudkortets gamla COP, rullande COP och b13-arkiv visar fortfarande
sin ursprungliga modell. Ny kylhistorik/period-EER från JSONL återstår; live
EER från dev2 kvarstår. Full sammanslagning och riktig HA-verifiering återstår.
Tester: 14 unittest, 2 JS-mocktest, b13:s befintliga Python/Chromium-mock-
och JS-regressioner med dev3-kort. Ingen verklig HA Core/Tuya körd här.
Rollback: återställ dev2-filerna, ta bort profil-JSON om så önskas. Behåll
råloggar, Field-resultat och milestones. Följ backup-rutinen ovan.
