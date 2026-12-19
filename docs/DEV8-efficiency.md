# dev8 · Live COP and EER

Enable native sampling with the existing [dev6 configuration](DEV6-native-telemetry.md).
The six standalone measurement sensors use the same instantaneous result as the
native card. Values are dimensionless (W/W), with two suggested display decimals.
Use the entity registry to check assigned IDs, especially after renaming.

| Suggested sensor suffix after climatecentral_ | Mode | Basis |
| --- | --- | --- |
| cop_gross / cop_net | heat | sensible |
| eer_gross / eer_net | cool | sensible |
| eer_total_gross / eer_total_net | cool | total, including humidity |

Only active, valid samples produce numbers. Missing inputs, inactive modes,
communication loss and excluded defrost samples leave gaps. A missing net value
does not invalidate gross. Total cooling needs suitable humidity measurements.
No template, historical replay, controls or calibration settings are changed.

The collapsed header uses sensible COP or EER during estimated active operation.
It labels net or gross explicitly, preferring net. With native collection enabled,
missing native results stay blank. With it disabled or absent, the Lyfco card can
use the legacy performance v2 result, or the older heat sample if v2 is absent.
Legacy readings never populate the six native sensors.

For HA verification, check a live sample against native telemetry, pause the
compressor and check that the reading clears. Check cooling separately when
conditions allow. This development build has not been validated on hardware.
