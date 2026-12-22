# Tamil Nadu E-Way Bill Rule Sources

Runtime reference files:

- `TN_Notification_09_2018.pdf`
  - Commissioner of State Tax Notification No. 09/2018 dated 31 May 2018.
  - Effective 2 June 2018.
  - Tamil Nadu intrastate consignments not exceeding ₹1,00,000 are exempt.
  - Its Annexure goods are exempt for Tamil Nadu intrastate movement irrespective of value.
  - SHA-256: `0c78d3b2ccd1515ad4c09ec8a9a68f0955402af5c083472f8db5f80dcb569810`

- `TN_GST_Third_Amendment_Rules_2017_Gazette_279.pdf`
  - G.O. Ms. No. 100 / SRO A-40(a)/2017 dated 30 August 2017.
  - Contains the Tamil Nadu Rule 138 Annexure applicable to interstate and intrastate movement.
  - SHA-256: `d2666bc45bd385c23cb61300900f79ba3bbf60706acb595e3cc2dafdc4954247`

- `TN_EWaybill_Exemption_HSN_Master.xlsx`
  - Expanded deterministic HSN mapping supplied for the above notifications.
  - Includes source notification, applicability, source line, HSN digit level, description, and match type.
  - SHA-256: `9d266577f3c9c859b4f1a05ba8b5f15045866eebc20e135c62f6df2e762f0f82`

The runtime lookup uses exact HSN entries from the expanded master. It does not infer exemption from a broad `startswith()` list.
