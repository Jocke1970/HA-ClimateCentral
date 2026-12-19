ClimateCentral 2026.12.0b14-dev1 — Economy Calendar & Milestones (utvecklingsversion)

Bygger på b13 + UI Patch 2. Denna ZIP är ett tillägg, inte en komplett b14-release.
Installera endast om b13 redan finns. Ta backup av kortet och paketkatalogen.
Kopiera legacy/custom_components/climatecentral_history/ till /config/custom_components/.
Kopiera packages/lyfco_12k_duo/lyfco_12k_duo_history.yaml till motsvarande katalog.
Ersätt www/lyfco_12k_duo/climatecentral-card.js.
Kör ha core check, starta om HA vid godkänd kontroll och Ctrl+F5.
Under Diagnostik och statistik finns Historisk värmeekonomi.
Välj vecka/månad, navigera med pilar, välj mätvärde och klicka på ett datum.
Milestones skapas/redigeras/raderas i dagdetaljerna. Kategorier: hardware,
calibration, maintenance, software, note. Milestones sparas i HA Storage.
Lägg själv till XPS-milstolpen 2026-12-15, kategori hardware.
Schemamotorn och befintliga prestanda-, replay- och CSV-filer ändras inte.

Backend läser CSV-rådata (legacy/v1/v2) och summerar verkliga tidsintervall
med trapezoidintegration, högst 90 s mellan prover. Dubbletter hanteras;
konflikter, omstartsintervall, lägesövergångar och större luckor exkluderas.
Dygnsgränser följer HA:s tidszon. Kostnad beräknas med pris vid intervallstart.
Total COP = summerad värme / matchad elenergi, inte genomsnitt av dags-COP.
Gasolberäkning inkluderar 10,5 W fläkt och nominell 1,5 kW värmeeffekt.
Ursprunglig bruttohistorik använder historiskt loggad heat_w. Intervall med
misstänkt avfrostning/fel utesluts från jämförelsen, men el redovisas separat.
Värden är uppskattade från effektprover, inte elmätarens ackumulerade värden.
Månadens härledda bokslut skrivs atomiskt var femte minut till
lyfco_12k_duo_daily_YYYY-MM.json i paketkatalogen, med totalsumma. Föregående
månad sammanställs vid uppstart/månadsskifte om rådata finns. Äldre perioder
kan läsas via kalendern från rådata. Behåll därför CSV-filerna.
Kalenderval är gemensamt för HA-klienter. Historikåtgärder kräver HA-admin.
Saknad data visas som streck; aktuell dag är ett deldygn.

Kvarstår inför b14: nettoekonomi och retroaktiv kalibrering i kalendern,
separat EER/kyldrift och luftfuktighet, komplett gemensam prestandamotor,
kalibreringsvalidering och bättre milestone-redigerare. Milestones är än så
länge noteringar, inte automatiska kalibreringsgränser. Endast lokala Python-
och JS-tester, ingen verklig HA-verifiering eller webbläsartest av nya vyn.
Avinstallera tillägget genom att ta bort nya YAML-filen och integrationen,
återställa UI Patch 2 och starta om HA. Rådata och tidigare backend bevaras.
