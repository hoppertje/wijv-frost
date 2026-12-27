/**
 * All Dutch UI text lives here. Components import from this file only;
 * no Dutch strings elsewhere in the frontend.
 */
export const nl = {
  appTitle: "WIJV FROST",
  loading: "Laden…",
  statusOk: "Verbonden met de add-on",
  statusError: "Kan de status van de add-on niet ophalen",
  backendVersion: (version: string): string => `Add-on versie ${version}`,
  frontendVersion: (version: string): string => `Webpagina versie ${version}`,

  // Top bar
  dashboardLabel: "Dashboard",
  refresh: "Vernieuwen",
  menu: "Menu",
  menuSensors: "Sensoren",
  menuSettings: "Instellingen",
  menuStatus: "Status",
  menuHelp: "Uitleg",
  backToDashboard: "Terug naar dashboard",
  comingSoon: "Deze pagina komt in een volgende versie.",
  themeToDark: "Donker thema",
  themeToLight: "Licht thema",
  zoomOut: "Uitzoomen",

  // Time picker
  timeRange: "Periode",
  presets: {
    "6h": "Laatste 6 uur",
    "24h": "Laatste 24 uur",
    "7d": "Laatste 7 dagen",
    "30d": "Laatste 30 dagen",
    season: "Dit seizoen",
    year: "Dit jaar",
  },
  custom: "Aangepast",
  customFrom: "Van",
  customTo: "Tot",
  apply: "Toepassen",
  cancel: "Annuleren",
  noSeason: "Geen seizoen ingesteld",
  invalidRange: "De eindtijd moet na de begintijd liggen",

  // Dashboard
  noDashboards: "Er zijn nog geen dashboards.",
  createDashboard: "Dashboard maken",
  unknownDashboard: "Dit dashboard bestaat niet (meer).",
  configErrors: "De configuratie bevat fouten:",
  loadError: "Kan de gegevens niet ophalen",
  noData: "Geen gegevens in deze periode",
  panelMenu: "Paneelmenu",
  exportCsv: "Exporteer CSV",
  savePng: "Opslaan als PNG",
  exportError: "Exporteren mislukt",

  // Resolution label of a line panel
  resolutionRaw: "ruwe data",
  resolutionBucket: (seconds: number): string => {
    if (seconds === 60) return "per minuut";
    if (seconds === 3600) return "per uur";
    if (seconds === 86400) return "per dag";
    if (seconds === 604800) return "per week";
    if (seconds < 3600) return `per ${String(seconds / 60)} min`;
    if (seconds < 86400) return `per ${String(seconds / 3600)} uur`;
    return `per ${String(seconds / 86400)} dagen`;
  },

  // Legend of a line panel (values at the hovered time)
  legendMinMax: (min: string, max: string): string => `min ${min} – max ${max}`,
  legendToggle: "Klik om deze lijn te tonen of te verbergen",

  // Stat panel
  unavailable: "niet beschikbaar",
  rangeMin: "min",
  rangeMax: "max",

  // Age ("3 min geleden")
  ageNow: "zojuist",
  ageMinutes: (n: number): string => `${String(n)} min geleden`,
  ageHours: (n: number): string => `${String(n)} uur geleden`,
  ageDays: (n: number): string => (n === 1 ? "1 dag geleden" : `${String(n)} dagen geleden`),

  // Common editor buttons and save errors (spec §3.6 conflict rules)
  save: "Opslaan",
  saving: "Opslaan…",
  close: "Sluiten",
  edit: "Bewerken",
  remove: "Verwijderen",
  add: "Toevoegen",
  back: "Terug",
  next: "Volgende",
  yes: "Ja",
  no: "Nee",
  saved: "Opgeslagen",
  conflictTitle: "Iemand anders heeft dit intussen gewijzigd",
  conflictText:
    "Het bestand is gewijzigd sinds deze pagina het laadde (bijvoorbeeld in een ander venster of " +
    "via Samba). Laad de nieuwste versie; jouw wijzigingen op deze pagina vervallen dan.",
  conflictReload: "Opnieuw laden",
  invalidTitle: "De wijziging is niet opgeslagen",
  saveFailed: "Opslaan is mislukt",
  invalidNumber: "Geen geldig getal",

  // Dashboard edit mode (spec §6.3)
  editMode: "Bewerken",
  editDone: "Klaar met bewerken",
  newDashboard: "Nieuw dashboard",
  newDashboardName: "Nieuw dashboard",
  dashboardName: "Naam van het dashboard",
  setDefault: "Maak standaard",
  isDefault: "Standaarddashboard",
  deleteDashboard: "Dashboard verwijderen",
  confirmDeleteDashboard: (name: string): string =>
    `Dashboard "${name}" verwijderen? Dit gebeurt pas echt als je op Opslaan klikt.`,
  addLinePanel: "Grafiek toevoegen",
  addStatPanel: "Getal toevoegen",
  newLineTitle: "Nieuwe grafiek",
  newStatTitle: "",
  moveUp: "Omhoog",
  moveDown: "Omlaag",
  width: "Breedte",
  widths: { full: "Volle breedte", half: "Halve breedte", third: "Derde" },
  deletePanel: "Paneel verwijderen",
  confirmDeletePanel: (title: string): string => `Paneel "${title}" verwijderen?`,
  editPanel: "Paneel bewerken",
  untitled: "(zonder titel)",
  unsavedChanges: "Niet-opgeslagen wijzigingen",
  confirmDiscard: "Je wijzigingen gaan verloren. Doorgaan?",
  noPanels: "Dit dashboard heeft nog geen panelen. Voeg een grafiek of getal toe.",
  noDashboardsEdit: "Er zijn geen dashboards meer. Maak een nieuw dashboard of klik op Annuleren.",

  // Panel editor
  title: "Titel",
  sensors: "Meetpunten",
  addSensor: "Meetpunt toevoegen…",
  sameUnitOnly: (unit: string): string => `Alleen meetpunten met eenheid ${unit} passen in deze grafiek.`,
  colour: "Kleur",
  colourAuto: "automatisch",
  ySoftMin: "Y-as minstens tot (onder)",
  ySoftMax: "Y-as minstens tot (boven)",
  ySoftHint: "De y-as loopt minstens tot deze waarden, en verder als de gegevens dat vragen. Leeg = automatisch.",
  yAxis: "Y-as",
  referenceLines: "Referentielijnen",
  addReferenceLine: "Lijn toevoegen",
  refValue: "Waarde",
  refLabel: "Label",
  showBand: "Min/max-band tonen bij samengevatte gegevens",
  statSensor: "Meetpunt",
  chooseSensor: "Kies een meetpunt…",
  showRangeMinMax: "Min en max over de gekozen periode tonen",
  unknownMeetpunt: (key: string): string => `onbekend meetpunt (${key})`,
  noGroup: "Zonder groep",

  // Sensoren page (spec §6.4)
  menuProblems: (n: number): string => (n === 1 ? "1 meetpunt met een probleem" : `${String(n)} meetpunten met een probleem`),
  addMeetpunt: "Meetpunt toevoegen",
  noMeetpunten: "Er zijn nog geen meetpunten. Voeg er een toe met de knop hierboven.",
  health: {
    ok: "OK",
    not_found: "Sensor niet gevonden in Home Assistant",
    unavailable: "Niet beschikbaar",
    stale: "Geen gegevens",
    unlinked: "Niet gekoppeld",
    disabled: "Uitgeschakeld",
    retired: "Buiten gebruik",
  },
  healthSince: (text: string, since: string): string => `${text} sinds ${since}`,
  replaceSensor: "Sensor vervangen",
  linkSensor: "Sensor koppelen",
  reactivate: "Weer in gebruik nemen",
  retiredSection: (n: number): string => `Buiten gebruik (${String(n)})`,
  retiredHint:
    "Deze meetpunten verzamelen niets meer, bijvoorbeeld omdat de sensor uit Home Assistant is verwijderd. " +
    "De gegevens blijven bewaard en kunnen nog in grafieken worden getoond.",
  retire: "Buiten gebruik zetten",
  confirmRetire: (name: string): string =>
    `Meetpunt "${name}" buiten gebruik zetten? Er worden geen nieuwe waarden meer opgeslagen en de ` +
    `koppeling met de sensor stopt nu. De gegevens blijven bewaard en blijven zichtbaar in grafieken. ` +
    `Met "Weer in gebruik nemen" koppel je later een (nieuwe) sensor.`,
  retireHint: "Is de sensor uit Home Assistant verwijderd en komt er geen vervanger? Zet het meetpunt dan buiten gebruik.",
  step1: "Stap 1 van 2: kies een sensor uit Home Assistant",
  step2: "Stap 2 van 2: naam en groep",
  search: "Zoeken…",
  noEntities: "Geen sensoren gevonden.",
  entitiesError: "Kan de sensoren van Home Assistant niet ophalen.",
  name: "Naam",
  group: "Groep",
  groupHint: "Optioneel; meetpunten met dezelfde groep staan bij elkaar.",
  addDone: "Meetpunt toevoegen",
  defaultsNote:
    "Het meetpunt krijgt detailniveau \"Normaal\" en instellingen op basis van de eenheid; je kunt ze later aanpassen bij Bewerken.",
  detailLevel: "Detailniveau",
  detail: {
    high: "Hoog detail",
    normal: "Normaal",
    low: "Laag detail",
    custom: "Aangepast",
  },
  detailHint: "Bepaalt hoe vaak en bij hoeveel verandering waarden worden opgeslagen. De niveaus stel je in onder Instellingen.",
  customHint: "Dit meetpunt heeft eigen instellingen (zie Geavanceerd). Kies een niveau om weer de standaard te volgen.",
  presetRulesNote: (level: string): string =>
    `Deze waarden komen van het detailniveau "${level}". Wijzig je er een, dan krijgt dit meetpunt eigen instellingen ("Aangepast").`,
  setDetail: "Detailniveau instellen",
  setDetailIntro: "Kies een detailniveau en de meetpunten waarvoor het moet gelden.",
  selectAll: "Alles",
  selectNone: "Niets",
  customMark: "eigen instellingen",
  applyDetail: (n: number): string => (n === 1 ? "Toepassen op 1 meetpunt" : `Toepassen op ${String(n)} meetpunten`),
  confirmOverwriteCustom: (n: number): string =>
    `${n === 1 ? "1 gekozen meetpunt heeft" : `${String(n)} gekozen meetpunten hebben`} eigen instellingen. Die gaan verloren. Doorgaan?`,
  noUnit: "zonder eenheid",
  replaceIntro: (unit: string): string =>
    `Kies de nieuwe sensor. Je ziet alleen sensoren met dezelfde eenheid (${unit}) die nog niet gekoppeld zijn; de meest waarschijnlijke staan bovenaan.`,
  replaceConfirm: (oldId: string | null, newName: string): string =>
    oldId === null
      ? `"${newName}" koppelen aan dit meetpunt? Het meetpunt verzamelt vanaf nu waarden van deze sensor.`
      : `${oldId} vervangen door "${newName}"? De oude koppeling stopt nu en de nieuwe begint nu. De grafiek loopt door, hooguit met een kort gat.`,
  newest: "nieuw",
  enabled: "Waarden verzamelen (ingeschakeld)",
  advanced: "Geavanceerd",
  decimals: "Decimalen",
  decimalsLocked: "Vast: er zijn al gegevens opgeslagen met dit aantal decimalen.",
  deadband: "Minimale verandering (deadband)",
  minInterval: "Minimale tijd tussen opslaan (s)",
  maxInterval: "Maximale tijd tussen opslaan (s)",
  staleTimeout: "Geen-gegevens-melding na (s, leeg = uit)",
  validMin: "Geldig vanaf",
  validMax: "Geldig tot",
  bands: "Banden (andere instellingen per waardebereik)",
  bandFrom: "Van",
  bandTo: "Tot",
  addBand: "Band toevoegen",
  bandOverlap: (a: number, b: number): string => `Band ${String(a + 1)} en band ${String(b + 1)} overlappen.`,
  technical: "Technische details",
  key: "Sleutel",
  currentEntity: "Huidige sensor",
  none: "geen",
  periodLine: (entity: string, from: string, to: string | null, source: string | null): string =>
    `Gekoppeld aan ${entity} van ${from} ${to === null ? "tot nu" : `tot ${to}`}${source === null ? "" : ` (${source})`}`,
  /** Where a period's data came from (spec §6.4 "Technische details"); null: live. */
  periodSource: {
    live: null,
    import: "InfluxDB",
    ha_states: "HA-historie",
    ha_5min: "HA 5-minutengemiddelden",
    ha_hour: "HA uurgemiddelden",
  },
  noPeriods: "Nog nooit gekoppeld.",
  ignoredCount: (n: number): string => `Genegeerde waarden (buiten geldig bereik) sinds de start: ${String(n)}`,
  removeMeetpunt: "Meetpunt verwijderen",
  confirmRemoveMeetpunt: (name: string): string =>
    `Meetpunt "${name}" verwijderen? Er worden geen nieuwe waarden meer opgeslagen en het meetpunt ` +
    `verdwijnt uit de app, ook uit grafieken. De opgeslagen gegevens blijven bewaard in de database; als ` +
    `je later een meetpunt met dezelfde sleutel toevoegt, is de oude geschiedenis weer zichtbaar.\n\n` +
    `Wil je de gegevens in grafieken blijven zien? Kies dan "Annuleren" en gebruik "Buiten gebruik zetten".`,
  value: "Waarde",
  age: "Bijgewerkt",

  // Instellingen (spec §6.5)
  seasons: "Seizoenen",
  presetsTitle: "Detailniveaus",
  presetsHint:
    "Per eenheid drie niveaus: hoe groot een verandering moet zijn en hoe lang er minimaal tussen twee opgeslagen waarden zit. " +
    "Een wijziging geldt meteen voor alle meetpunten met dat niveau (niet voor meetpunten met eigen instellingen). " +
    "Eenheden zonder eigen regel gebruiken \"Overige eenheden\".",
  otherUnits: "Overige eenheden",
  presetsUsedBy: (n: number): string => (n === 1 ? "1 meetpunt" : `${String(n)} meetpunten`),
  addUnitPresets: "Eenheid toevoegen",
  chooseUnit: "Kies een eenheid…",
  removeUnitPresets: "Eenheid verwijderen",
  resetPresets: "Standaardwaarden herstellen",
  confirmResetPresets: "Alle detailniveaus terugzetten naar de standaardwaarden? Dit gebeurt pas echt als je op Opslaan klikt.",
  seasonsHint: "Een seizoen loopt van de begindatum tot en met de einddatum. Seizoenen mogen niet overlappen.",
  seasonName: "Naam",
  seasonStart: "Begin",
  seasonEnd: "Einde (t/m)",
  addSeason: "Seizoen toevoegen",
  newSeasonName: (year: number): string => `Seizoen ${String(year)}/${String((year + 1) % 100).padStart(2, "0")}`,

  // Status page (spec §6.5)
  statusOverall: "Algemene status",
  statusMessage: "Melding",
  haConnection: "Verbinding met Home Assistant",
  connected: "verbonden",
  disconnected: "niet verbonden",
  collecting: "Verzamelen",
  collectingOff: "uit (database-update mislukt)",
  lastCommit: "Laatste opslag",
  never: "nog niet",
  bufferSize: "Waarden in buffer",
  paused: "Gepauzeerd voor back-up",
  dbSize: "Databasegrootte",
  rollupLag: "Achterstand samenvattingen",
  timeZoneLabel: "Tijdzone",
  configErrorsLabel: "Fouten in configuratiebestanden",
  noErrors: "geen",
  ignoredLabel: "Genegeerde waarden per meetpunt",
  versionBackend: "Versie add-on",
  versionFrontend: "Versie webpagina",
  importTitle: "InfluxDB-import",
  importIntro:
    "Hiermee neem je oude metingen over uit de InfluxDB-export. Zet het exportbestand (en eventueel mapping.json) in de importmap, scan het bestand, controleer de koppeling en start de import.",
  importFilesLabel: "Bestand",
  importNoFiles: (dir: string): string => `Geen bestanden gevonden. Zet het exportbestand in ${dir}.`,
  importDirHint: (dir: string): string => `Importmap: ${dir}`,
  importFileOption: (name: string, mb: string, date: string, scanned: boolean): string =>
    `${name} (${mb} MB, ${date})${scanned ? " – gescand" : ""}`,
  importMappingFile: "mapping.json gevonden; de koppeling wordt daaruit vooraf ingevuld.",
  importNoMappingFile: "Geen mapping.json gevonden; alle reeksen staan op overslaan.",
  importScan: "Scannen",
  importRescan: "Opnieuw scannen",
  importReloadMapping: "Koppeling opnieuw laden",
  importReloadMappingHint: "Gooit je wijzigingen weg en vult de koppeling opnieuw in vanuit mapping.json.",
  importScanFirst: "Scan dit bestand eerst; daarna verschijnt de koppeling.",
  importScanning: (file: string): string => `Bezig met scannen van ${file}…`,
  importImporting: (file: string): string => `Bezig met importeren van ${file}…`,
  importBytes: (read: string, total: string): string => `${read} van ${total} MB gelezen`,
  importBusyNote: "Je kunt deze pagina verlaten; het verzamelen van nieuwe waarden gaat door.",
  importScanSummary: (file: string, date: string, lines: string, sources: number, unparseable: string): string =>
    `Scan van ${file} (${date}): ${lines} regels, ${String(sources)} reeksen, ${unparseable} onleesbare regels.`,
  importFailed: "Mislukt",
  // Mapping table
  importMappingTitle: "Koppeling",
  importMappingHelp:
    "Kies per oude reeks een bestaand meetpunt (alleen met dezelfde eenheid), een nieuw meetpunt of overslaan. Meerdere reeksen mogen naar één meetpunt; waar ze in tijd overlappen, wint de reeks die later begon.",
  importFilter: "Zoeken",
  importOnlyMapped: "Alleen gekoppelde reeksen",
  importColSource: "Reeks",
  importColUnit: "Eenheid",
  importColCount: "Punten",
  importColPeriod: "Periode",
  importColTarget: "Meetpunt",
  importSkip: "Overslaan",
  importNewOption: "Nieuw meetpunt…",
  importNewSuffix: " (nieuw)",
  importExistingGroup: "Bestaande meetpunten",
  importNewGroup: "Nieuwe meetpunten",
  importNoUnit: "–",
  importPeriod: (from: string, to: string): string => `${from} – ${to}`,
  importOverlap: (other: string, from: string, to: string, wins: boolean): string =>
    `Overlapt met ${other} van ${from} tot ${to}; ${wins ? "deze reeks wint" : "die reeks wint"}.`,
  importLiveCut: (date: string): string => `Live gegevens vanaf ${date}; punten daarna worden niet geïmporteerd.`,
  importRows: (shown: number, total: number): string => `${String(shown)} van ${String(total)} reeksen`,
  importNewTitle: "Nieuwe meetpunten",
  importNewHelp: "Deze meetpunten worden bij de import aangemaakt. De sleutel ligt vast; naam en groep kun je later ook nog op de pagina Sensoren wijzigen.",
  importNewKey: "Sleutel",
  importNewName: "Naam",
  importNewGroupLabel: "Groep",
  importNewSources: (n: number): string => (n === 1 ? "1 reeks" : `${String(n)} reeksen`),
  importMappingFileErrors: "mapping.json bevat fouten en is niet gebruikt:",
  importUnknownSources: (list: string): string => `Reeksen uit mapping.json die niet in de scan staan: ${list}`,
  importProblemsTitle: "Dit moet eerst opgelost worden:",
  importProblem: (
    code: string,
    source: string,
    target: string,
    sourceUnit: string,
    targetUnit: string,
    decimals: string,
    stored: string,
  ): string => {
    switch (code) {
      case "unknown_source":
        return `Reeks ${source} staat niet in de scan.`;
      case "unknown_meetpunt":
        return `${source}: meetpunt ${target} bestaat niet.`;
      case "unit_mismatch":
        return `${source}: eenheid ${sourceUnit} past niet bij meetpunt ${target} (${targetUnit}).`;
      case "decimals_locked":
        return `${target}: ${decimals} decimalen kan niet; er zijn al gegevens met ${stored} decimalen.`;
      default:
        return `${code}: ${source} ${target}`;
    }
  },
  importSummary: (sources: number, targets: number, created: number): string =>
    `${String(sources)} reeksen naar ${String(targets)} meetpunten (${String(created)} nieuw).`,
  importStart: "Import starten",
  importConfirmTitle: "Import starten?",
  importConfirmText:
    "De import leest het hele bestand opnieuw en kan tientallen minuten duren. Het verzamelen van nieuwe waarden gaat intussen gewoon door. Nieuwe meetpunten worden aangemaakt. De import nog een keer doen geeft hetzelfde resultaat.",
  importConfirmStart: "Starten",
  importPreviewFailed: "De koppeling kon niet gecontroleerd worden:",
  // Result
  importResultTitle: "Laatste import",
  importResultWhen: (file: string, date: string, duration: string): string =>
    `${file}, klaar op ${date}, duur ${duration}.`,
  importResultTotal: (imported: string, lines: string, unparseable: string): string =>
    `${imported} punten geïmporteerd uit ${lines} regels; ${unparseable} onleesbare regels.`,
  importSkippedTitle: "Overgeslagen punten",
  importSkipped: {
    out_of_range: "Buiten geldig bereik",
    after_live: "Na start live gegevens",
    overlap: "Overlap (andere reeks wint)",
    unit_mismatch: "Andere eenheid",
    existing: "Al aanwezig uit HA-historie",
    non_numeric: "Geen getal",
    unmapped: "Niet gekoppeld",
  },
  importColMeetpunt: "Meetpunt",
  importColImported: "Geïmporteerd",
  importColRows: "Opgeslagen",
  importColSkipped: "Overgeslagen",
  importColReplaced: "Vervangen (HA)",
  importResultReplaced: (n: string): string =>
    `${n} minder gedetailleerde waarden uit Home Assistant (5-minuten- of uurgemiddelden) vervangen.`,
  jobOtherBusy: "Er loopt al een andere taak op deze pagina; wacht tot die klaar is.",

  // HA history import (spec §3.8, §6.5)
  haTitle: "Historie uit Home Assistant",
  haIntro:
    "Vult tijd zonder gegevens aan uit de geschiedenis die Home Assistant zelf bewaart: sensoren die niet in de InfluxDB-export zitten, de tijd tussen het einde van de export en de start van deze app, en later toegevoegde meetpunten. Gegevens met meer detail vervangen gegevens met minder detail, nooit andersom. Controleer eerst; daarbij wordt nog niets opgeslagen.",
  haFrom: "Van",
  haTo: "Tot en met",
  haFromHint: "Leeg: zo ver terug als Home Assistant gegevens heeft",
  haToHint: "Leeg: tot nu",
  haBadRange: "De begindatum moet vóór de einddatum liggen.",
  haMeetpunten: (chosen: number, total: number): string => `Meetpunten (${String(chosen)} van ${String(total)} gekozen)`,
  haNoEntities: "geen sensor",
  haCheck: "Controleren",
  haImport: "Importeren",
  haNeedsCheck: "Controleer eerst deze periode en selectie; daarna kun je importeren.",
  haNoMeetpunten: "Kies minstens één meetpunt.",
  haChecking: "Bezig met controleren…",
  haImporting: "Bezig met importeren uit Home Assistant…",
  haProgress: (done: number, total: number, current: string | null): string =>
    `${String(done)} van ${String(total)} meetpunten klaar${current === null ? "" : ` · nu: ${current}`}`,
  haFailed: "Mislukt",
  haCheckTitle: "Controle",
  haResultTitle: "Laatste import uit Home Assistant",
  haWhen: (date: string, duration: string): string => `Klaar op ${date}, duur ${duration}.`,
  haRequest: (from: string | null, to: string | null, count: number | null): string =>
    `Periode ${from ?? "zo ver terug als mogelijk"} tot ${to ?? "nu"}; ${count === null ? "alle meetpunten met een sensor" : count === 1 ? "1 meetpunt" : `${String(count)} meetpunten`}.`,
  haCheckOutdated: "Deze controle hoort bij een andere periode of selectie dan hierboven gekozen.",
  haTotalsCheck: (points: string, endMarkers: string, replaced: string): string =>
    `Er zouden ${points} waarden en ${endMarkers} onderbrekingen worden opgeslagen; ${replaced} minder gedetailleerde waarden worden vervangen.`,
  haTotalsImport: (points: string, endMarkers: string, replaced: string): string =>
    `${points} waarden en ${endMarkers} onderbrekingen opgeslagen; ${replaced} minder gedetailleerde waarden vervangen.`,
  haSkipped: (outOfRange: string, noMean: string, unitMismatch: string): string =>
    `Overgeslagen: ${outOfRange} buiten geldig bereik, ${noMean} zonder gemiddelde, ${unitMismatch} met een andere eenheid.`,
  haColMeetpunt: "Meetpunt",
  haColPresent: "Al aanwezig",
  haColWrites: "Aan te vullen",
  haColWritten: "Aangevuld",
  haPresent: (full: string, min5: string, hour: string): string => `volledig ${full} · 5 min ${min5} · uur ${hour}`,
  haSource: {
    ha_states: "volledig detail",
    ha_5min: "5-minutengemiddelden",
    ha_hour: "uurgemiddelden",
  },
  haWrite: (source: string, entity: string, points: string, from: string, to: string, replaced: string | null): string =>
    `${source} van ${entity}: ${points} waarden, ${from} – ${to}${replaced === null ? "" : `; ${replaced} minder gedetailleerde waarden vervangen`}`,
  haNothing: "Niets aan te vullen",
  haProblem: {
    no_entities: "Geen sensor gekoppeld.",
    no_data: "Home Assistant heeft geen gegevens voor de tijd die nog leeg is.",
    unit_mismatch: (entity: string, source: string, unit: string): string =>
      `${entity} (${source}) heeft een andere eenheid (${unit}); overgeslagen.`,
  },
  haConfirmTitle: "Importeren uit Home Assistant?",
  haConfirmText:
    "Home Assistant wordt opnieuw bevraagd en de lege tijd wordt per meetpunt aangevuld zoals bij de controle. Minder gedetailleerde gegevens in die tijd worden vervangen. Dit kan even duren; het verzamelen van nieuwe waarden gaat intussen door. Nog een keer importeren voegt niets nieuws toe.",
  haConfirmStart: "Importeren",
  /** A duration in seconds as days and hours ("3 d 4 u", "5 u", "0"). */
  haDuration: (seconds: number): string => {
    if (seconds <= 0) return "0";
    const days = Math.floor(seconds / 86400);
    const hours = Math.round((seconds % 86400) / 3600);
    if (days === 0) return hours === 0 ? "< 1 u" : `${String(hours)} u`;
    return hours === 0 ? `${String(days)} d` : `${String(days)} d ${String(hours)} u`;
  },
  importCreated: "nieuw",
  importDuration: (seconds: number): string =>
    seconds < 90 ? `${String(Math.round(seconds))} s` : `${String(Math.round(seconds / 60))} min`,
  seconds: (n: number): string => `${String(n)} s`,
  megabytes: (mb: string): string => `${mb} MB`,
} as const;

/** The Uitleg page (spec §6.5): sections with a title and paragraphs, in plain Dutch. */
export const helpSections: readonly { title: string; paragraphs: readonly string[] }[] = [
  {
    title: "Wat doet deze app?",
    paragraphs: [
      "WIJV FROST bewaart de metingen van sensoren in Home Assistant (zoals de temperatuur van de ijsvloer) jarenlang en laat ze zien in grafieken. Een sensor die je volgt heet hier een meetpunt.",
      "Een meetpunt blijft hetzelfde, ook als de sensor erachter wordt vervangen. Zo loopt de grafiek van \"Noord 2 – ijsvloer\" gewoon door, ook als er een nieuwe sensor is opgehangen.",
    ],
  },
  {
    title: "Hoe worden waarden opgeslagen?",
    paragraphs: [
      "Niet elke meting wordt bewaard. Een nieuwe waarde wordt alleen opgeslagen als hij genoeg verschilt van de vorige (de \"deadband\", bijvoorbeeld 0,1 °C) en er niet te kort geleden al iets is opgeslagen (de minimale tijd). Kleine schommelingen kosten zo geen ruimte.",
      "Banden: rond het vriespunt is precisie belangrijk. Daarom kan een meetpunt per waardebereik andere instellingen hebben. Standaard wordt een temperatuur onder 3 °C al bij 0,02 °C verschil opgeslagen, en vaker.",
      "Detailniveaus: elk meetpunt heeft een detailniveau: \"Hoog detail\", \"Normaal\" (standaard) of \"Laag detail\". Hoe vaak er per niveau wordt opgeslagen, stel je per eenheid één keer in onder Instellingen; dat geldt dan voor alle meetpunten met dat niveau. Met \"Detailniveau instellen\" op de Sensoren-pagina geef je veel meetpunten tegelijk een ander niveau. Een meetpunt kan ook eigen instellingen krijgen (\"Aangepast\") onder Geavanceerd.",
      "Hartslag: blijft een waarde lang gelijk, dan wordt hij toch om de paar minuten (de maximale tijd, standaard 5 minuten) opnieuw opgeslagen. Zo is te zien dat de sensor nog werkte.",
      "Gaten: als een sensor niet beschikbaar is, de verbinding met Home Assistant wegvalt of de app stopt, wordt dat vastgelegd. In de grafiek is dat een onderbreking van de lijn. Er wordt dus nooit een oude waarde doorgetrokken over een periode waarin niet gemeten werd.",
      "Waarden buiten het geldige bereik (bijvoorbeeld −127 °C van een losgeraakte sensor) worden genegeerd en geteld op de statuspagina.",
    ],
  },
  {
    title: "Een sensor toevoegen",
    paragraphs: [
      "Ga via Menu naar Sensoren en klik op \"Meetpunt toevoegen\". Kies in stap 1 de sensor uit Home Assistant (je kunt zoeken op naam). In stap 2 geef je het meetpunt een duidelijke naam en eventueel een groep, zoals \"IJsbaan noord\".",
      "De opslaginstellingen worden automatisch gekozen op basis van de eenheid. Je kunt ze aanpassen onder \"Geavanceerd\", maar dat is meestal niet nodig.",
      "Is een sensor kapot en vervangen? Gebruik dan \"Sensor vervangen\" bij het meetpunt. De app stelt de meest waarschijnlijke nieuwe sensor voor. De geschiedenis blijft bij het meetpunt.",
      "Is een sensor uit Home Assistant verwijderd en komt er geen vervanger? Kies dan bij \"Bewerken\" voor \"Buiten gebruik zetten\". Het meetpunt verzamelt niets meer, maar de gegevens blijven bewaard en zichtbaar in grafieken. Je vindt het onderaan de Sensoren-pagina onder \"Buiten gebruik\"; daar kun je het met \"Weer in gebruik nemen\" opnieuw aan een sensor koppelen.",
      "Een meetpunt verwijderen stopt het verzamelen en haalt het meetpunt uit de app, ook uit grafieken. De opgeslagen gegevens blijven wel in de database.",
    ],
  },
  {
    title: "Een dashboard of grafiek maken",
    paragraphs: [
      "Klik op \"Bewerken\" boven het dashboard. Je kunt dan een nieuw dashboard maken, de naam wijzigen, het als standaard instellen of het verwijderen.",
      "Met \"Grafiek toevoegen\" maak je een lijngrafiek. Kies een of meer meetpunten; in één grafiek passen alleen meetpunten met dezelfde eenheid. Je kunt kleuren, referentielijnen (bijvoorbeeld 0 °C) en een minimaal bereik van de y-as instellen. De grafiek laat meteen zien hoe het eruit komt te zien.",
      "Met \"Getal toevoegen\" maak je een paneel met de huidige waarde van één meetpunt in grote cijfers.",
      "Panelen kun je omhoog en omlaag schuiven en een breedte geven. Klik op \"Opslaan\" om alles te bewaren, of op \"Annuleren\" om de wijzigingen weg te gooien.",
      "Als iemand anders tegelijk iets heeft gewijzigd, krijg je een melding. Laad dan opnieuw en breng je wijziging nogmaals aan.",
    ],
  },
  {
    title: "Periode kiezen, seizoenen en zoomen",
    paragraphs: [
      "Bovenaan kies je de periode: de laatste uren of dagen, dit seizoen, dit jaar, een eerder seizoen of een eigen periode (Aangepast). Seizoenen stel je in onder Instellingen.",
      "Zoomen: sleep met de muis over een stuk van een grafiek om die periode te bekijken, of gebruik het scrollwiel. Wijs met de muis een moment in een grafiek aan om de waarden op dat moment in de legenda te zien; klik op een naam in de legenda om die lijn te verbergen of te tonen. Op een telefoon of tablet zoom je met twee vingers (knijpen) en schuif je met één vinger. Alle grafieken op het dashboard volgen dezelfde periode. Met \"Uitzoomen\" ga je een stap terug.",
      "Bij een lange periode worden waarden samengevat (bijvoorbeeld per uur of per dag). De lijn is dan het gemiddelde; de lichte band eromheen laat het minimum en maximum zien. Rechtsboven bij de grafiek staat hoe fijn de gegevens zijn (\"ruwe data\", \"per uur\", …).",
      "Let op bij windrichting: een gemiddelde richting over een uur of dag zegt weinig (het gemiddelde van 350° en 10° is 180°). Bekijk windrichting daarom bij voorkeur als ruwe data, met een korte periode.",
    ],
  },
  {
    title: "Exporteren",
    paragraphs: [
      "Via het menu van een paneel kun je de gegevens van de grafiek downloaden als CSV-bestand (te openen in Excel) of de grafiek opslaan als afbeelding (PNG). De export gebruikt de periode en de detaillering die je op dat moment ziet.",
    ],
  },
  {
    title: "Oude, geïmporteerde gegevens",
    paragraphs: [
      "Gegevens van vóór deze app kunnen uit de oude InfluxDB-database zijn overgenomen. Die zijn anders vastgelegd: elke meting van toen staat erin, zonder deadband en zonder hartslag. Een lange pauze tussen twee oude metingen wordt daarom als gat getoond, ook als de sensor toen wel werkte. Vergelijk oude en nieuwe periodes dus met enige voorzichtigheid.",
    ],
  },
  {
    title: "Gegevens uit Home Assistant",
    paragraphs: [
      "Tijd zonder gegevens kan worden aangevuld uit de geschiedenis die Home Assistant zelf bewaart (Status → Historie uit Home Assistant). Home Assistant bewaart elke meting en de gemiddelden per 5 minuten maar een beperkte tijd (standaard 10 dagen); gemiddelden per uur blijven altijd bewaard. Hoe verder terug, hoe minder detail er dus is.",
      "Een periode die met 5-minuten- of uurgemiddelden is aangevuld, heeft minder detail. De lijn laat dan per 5 minuten of per uur één gemiddelde waarde zien; korte pieken en dalen binnen die tijd zijn niet bewaard, en een minimum of maximum binnen zo'n periode is er niet. Was een sensor een deel van het uur niet beschikbaar, dan telt alleen de tijd dat hij wel werkte mee.",
      "Bij \"Technische details\" van een meetpunt staat per periode waar de gegevens vandaan komen: InfluxDB, HA-historie (elke meting), HA 5-minutengemiddelden of HA uurgemiddelden.",
    ],
  },
  {
    title: "De statuspagina lezen",
    paragraphs: [
      "Algemene status \"ok\" betekent dat alles werkt. Bij een fout staat er een melding bij; vaak verschijnt ook een melding in Home Assistant.",
      "Verbinding met Home Assistant: moet \"verbonden\" zijn. Laatste opslag: waarden worden ongeveer elke minuut naar de database geschreven; deze tijd hoort dus recent te zijn. Waarden in buffer: wat nog wacht op opslag, normaal een klein getal.",
      "Achterstand samenvattingen: hoe ver de samenvattingen per uur en per dag achterlopen; een paar minuten is normaal. Fouten in configuratiebestanden: een bestand dat met de hand is aangepast en niet klopt; de vorige versie blijft dan in gebruik.",
      "Genegeerde waarden: per meetpunt hoeveel metingen buiten het geldige bereik vielen sinds de app gestart is. Veel genegeerde waarden kunnen wijzen op een kapotte sensor.",
      "Historie uit Home Assistant: kies een periode en meetpunten en klik op \"Controleren\". Per meetpunt zie je hoeveel tijd er al gegevens zijn (volledig, per 5 minuten of per uur) en wat er aangevuld of vervangen zou worden. Klopt dat, klik dan op \"Importeren\".",
    ],
  },
];
