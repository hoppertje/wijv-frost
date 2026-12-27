"""All Dutch user-facing text of the backend: HA notifications, health sensors, API errors."""

from __future__ import annotations

from typing import Final

NOTIFICATION_TITLE: Final = "WIJV FROST"

NOTIFICATIONS: Final[dict[str, str]] = {
    "wijv_frost_write_error": (
        "Het opslaan van meetwaarden lukt al 10 minuten niet. De waarden blijven in het "
        "geheugen bewaard (tot 24 uur) en worden opgeslagen zodra het weer lukt. "
        "Bekijk het logboek van de app."
    ),
    "wijv_frost_buffer_overflow": (
        "Meetwaarden konden meer dan 24 uur niet worden opgeslagen. De oudste waarden zijn "
        "verwijderd. Bekijk het logboek van de app."
    ),
    "wijv_frost_config_invalid": (
        "Een configuratiebestand is ongeldig: {files}. De laatst geldige versie blijft in "
        "gebruik. Herstel het bestand; de fout staat op de statuspagina."
    ),
    "wijv_frost_migration_failed": (
        "De database kon niet worden bijgewerkt naar de nieuwe versie. Er worden geen "
        "meetwaarden verzameld. Zet de back-up van voor de update terug of bekijk het "
        "logboek van de app.\n\nFout: {error}"
    ),
    "wijv_frost_backup_timeout": (
        "Een back-up was na 30 minuten nog niet klaar. Het opslaan van meetwaarden is "
        "automatisch hervat. Controleer of de back-up gelukt is."
    ),
}

STATUS_OK: Final = "Alles werkt"
STATUS_MIGRATION_FAILED: Final = "Database-update mislukt: {error}"
STATUS_WRITE_FAILING: Final = "Opslaan van meetwaarden mislukt"
STATUS_CONFIG_INVALID: Final = "Ongeldig configuratiebestand: {files}"

SENSOR_NAMES: Final[dict[str, str]] = {
    "sensor.wijv_frost_status": "WIJV FROST status",
    "sensor.wijv_frost_last_write": "WIJV FROST laatste opslag",
    "sensor.wijv_frost_db_size": "WIJV FROST databasegrootte",
}

ERROR_FORBIDDEN: Final = "Geen toegang."
ERROR_BACKUP_PAUSE: Final = "Het pauzeren voor de back-up is mislukt."
ERROR_BAD_SERIES: Final = (
    "Ongeldig verzoek: geef sensors (gescheiden door komma's), from en to (unix-seconden), "
    "met from kleiner dan to."
)
ERROR_BAD_SENSORS: Final = "Ongeldig verzoek: geef sensors (gescheiden door komma's)."
ERROR_BAD_BODY: Final = "Ongeldig verzoek: verwacht JSON met base_hash en config."
ERROR_UNKNOWN_SENSOR: Final = "Onbekend meetpunt: {keys}."
ERROR_CONFIG_CONFLICT: Final = (
    "Het bestand is intussen gewijzigd. Laad de pagina opnieuw en probeer het nog eens."
)
ERROR_CONFIG_BROKEN: Final = (
    "Het bestand op schijf is ongeldig. Herstel het bestand of laad de pagina opnieuw."
)
ERROR_CONFIG_INVALID: Final = "De wijziging is ongeldig en is niet opgeslagen."
ERROR_DATABASE: Final = "De database kon niet worden gelezen."

ERROR_IMPORT_FILE: Final = (
    "Onbekend bestand. Kies een bestand uit de map import in de configuratiemap van de app."
)
ERROR_IMPORT_BUSY: Final = "Er loopt al een scan of import. Wacht tot die klaar is."
ERROR_IMPORT_NO_SCAN: Final = (
    "Scan het bestand eerst (opnieuw); het is nog niet gescand of is gewijzigd."
)
ERROR_IMPORT_INVALID: Final = "De koppeling is ongeldig; bekijk de gemarkeerde regels."
ERROR_IMPORT_EMPTY: Final = "Er is geen enkele reeks aan een meetpunt gekoppeld."
ERROR_IMPORT_BODY: Final = (
    "Ongeldig verzoek: verwacht JSON met file, mapping en eventueel new_meetpunten."
)
IMPORT_SCAN_FAILED: Final = "Scannen mislukt: {error}"
IMPORT_FAILED: Final = "Importeren mislukt: {error}"
IMPORT_INTERRUPTED: Final = (
    "De import is onderbroken (de app is gestopt). Start de import opnieuw; "
    "dubbel importeren kan geen kwaad."
)
IMPORT_CONFIG_FAILED: Final = (
    "De meetwaarden zijn geïmporteerd, maar meetpunten.json kon niet worden bijgewerkt: {error}"
)
ERROR_HA_HISTORY_BODY: Final = (
    "Ongeldig verzoek: verwacht JSON met from en to (unix-seconden of null, from kleiner dan "
    "to) en keys (een lijst met meetpunten of null)."
)
ERROR_HA_CHECK_REQUIRED: Final = (
    "Controleer eerst deze periode en selectie; daarna kun je importeren."
)
ERROR_HA_NOT_CONNECTED: Final = "Er is geen verbinding met Home Assistant."
HA_HISTORY_FAILED: Final = "Historie uit Home Assistant ophalen mislukt: {error}"
HA_HISTORY_INTERRUPTED: Final = (
    "De import uit Home Assistant is onderbroken (de app is gestopt). Start hem opnieuw; "
    "wat al is geïmporteerd blijft staan en wordt niet dubbel geschreven."
)
HA_HISTORY_CONFIG_FAILED: Final = (
    "meetpunten.json kon niet worden bijgewerkt; de import is gestopt: {error}"
)
ERROR_BAD_REPLACE: Final = "Ongeldig verzoek: verwacht JSON met base_hash en entity_id."
ERROR_BAD_RETIRE: Final = "Ongeldig verzoek: verwacht JSON met base_hash."
ERROR_BAD_ADD: Final = "Ongeldig verzoek: verwacht JSON met base_hash, entity_id, name en group."
ERROR_UNKNOWN_MEETPUNT: Final = "Dit meetpunt bestaat niet (meer)."
ERROR_UNKNOWN_ENTITY: Final = "Deze sensor is niet gevonden in Home Assistant."

ERROR_BAD_EXPORT: Final = (
    "Ongeldig verzoek: geef sensors (gescheiden door komma's), from en to (unix-seconden, "
    "from kleiner dan to) en eventueel bucket (raw of een geldige stapgrootte in seconden)."
)
ERROR_EXPORT_TOO_LARGE: Final = (
    "De export wordt te groot (meer dan {rows} regels). Kies een kortere periode of een "
    "grovere resolutie."
)
