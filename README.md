# State of Decay 2 TEXT TOOL — Flego

Samostatný lokalizačný nástroj pre hru **State of Decay 2** (Unreal Engine 4.13, vlastný `.pak` formát `0x00010003` s LZ4 kompresiou). Nevyžaduje QuickBMS, u4pak ani žiadne externé knižnice — všetko je implementované v jednom `.exe` súbore.

## Ako používať

Nástroj **nehľadá hru po diskoch ani v registroch** — zorientuje sa priamo v priečinku, v ktorom sa nachádza (a v jeho podpriečinkoch).

1. Skopíruj `State of Decay 2_TEXT_TOOL_Flego.exe` priamo do priečinka hry (napr. `State of Decay 2\` alebo `State of Decay 2\Content\`).
2. **Prvé spustenie (extrakcia):**
   - Ak vedľa nástroja neexistujú `ORIGINAL.TXT` a `PREKLAD.TXT`, nástroj naskenuje základné `pakchunk*.pak` archívy, vyhľadá všetky `.locres` súbory pre zvolený jazyk (aktuálne `en-US/Game.locres` — 137 334 záznamov → **97 034 unikátnych riadkov**), odstráni duplicity a vytvorí `ORIGINAL.TXT` a `PREKLAD.TXT` (UTF-8, prísne 1 riadok = 1 text).
3. **Druhé spustenie (import + oprava fontov):**
   - Ak vedľa nástroja existujú `ORIGINAL.TXT` a `PREKLAD.TXT`, nástroj skontroluje počet riadkov, upozorní na odlišné značky `{...}` / `<...>`, automaticky opraví chýbajúcu SK+CZ diakritiku vo všetkých UI fontoch (3 vektorové Iggy fonty v `common_art.uasset` + 6 UMG fontov) a vytvorí `z_StateOfDecay2_SK_P.pak` priamo do priečinka **`StateOfDecay2\Content\Paks`**:
     - **Xbox Game Pass / MS Store:** `<disk>:\XboxGames\State of Decay 2\Content\StateOfDecay2\Content\Paks\`
     - **Steam / Epic / PC:** `<disk>:\SteamLibrary\steamapps\common\State of Decay 2\StateOfDecay2\Content\Paks\`

## Automatická oprava fontov (SK + CZ, 40/40 znakov)

Hra **State of Decay 2** používa **dva nezávislé UI systémy**, pričom v oboch pôvodne chýba **20/40** slovenských a českých znakov (`čďěĺľňŕřťůČĎĚĹĽŇŔŘŤŮ`):

1. **Hlavné Iggy (Flash) UI** (`StateOfDecay2/Content/Art/UI/common_art.uasset` — hlavné menu, Nastavenia, Gamma, HUD, pauza, správa základne, mapa, notifikácie atď.):
   - Obsahuje 3 vstavané vektorové fonty (`Helvetica Neue LT Std 77 Bold Condensed`, `Helvetica Neue LT Std 57 Condensed`, `ChunkFive Roman+Amasis eText Regular`).
   - Nástroj do každého z nich priamo pri importe **vygeneruje chýbajúce vektorové znaky z pôvodných kriviek samotného fontu** (vrátane slovenského/českého mäkčeňa pri `ď, ľ, ť, Ľ`, dĺžňa, mäkčeňa aj krúžku pri `ů/Ů`), takže **zostáva zachovaný originálny vzhľad hry** bez nutnosti distribuovať komerčné fonty.
2. **Novšie UMG UI** (`StateOfDecay2/Content/UI/common_art_assets/source/fonts/` — napr. Curveball nastavenia, Journal, načítanie):
   - 6 fontov (`HelveticaNeueLTStd-Cn+ARIALN`, `helveticaneueltstd-cn`, `HelveticaNeueLTStd-BdCn+ARIALN`, `belveticaneueltstdcn-bold`, `Chunkfive+AmasisET-Bold`, `chunkfive_0`) sa automaticky nahradí za zodpovedajúce fonty so **40/40 SK+CZ diakritikou** (systémové `arialn.ttf` / `arialnb.ttf` / `georgiab.ttf`, prípadne vstavané herné fonty `Roboto-Regular.ttf` / `Roboto-Bold.ttf`).
   - `Roboto` už natívne obsahuje 40/40 SK+CZ a zostáva pôvodný.

## Zdieľanie prekladu v komunite

Stačí zdieľať tieto 3 súbory:
1. `State of Decay 2_TEXT_TOOL_Flego.exe`
2. `ORIGINAL.TXT`
3. `PREKLAD.TXT`

Hráč ich skopíruje do priečinka svojej nainštalovanej hry a spustí `State of Decay 2_TEXT_TOOL_Flego.exe`.

## Voliteľné parametre príkazového riadku

```text
"State of Decay 2_TEXT_TOOL_Flego.exe" [cesta_k_hre] [parametre]
```

| Parameter | Popis |
| :--- | :--- |
| `--game <cesta>` | Voliteľná cesta k hre alebo priečinku `Paks` |
| `--install-dir <cesta>` | Vlastný cieľový priečinok pre patch (predvolene `StateOfDecay2\Content\Paks`) |
| `--extract` | Vynúti extrakciu `ORIGINAL.TXT` a `PREKLAD.TXT` |
| `--import` | Vynúti import prekladu |
| `--update` | Aktualizuje TXT súbory o nové texty z patchu hry (vytvorí `.bak` zálohy a zachová preklady) |
| `--restore` | Odstráni `z_StateOfDecay2_SK_P.pak` zo `StateOfDecay2\Content\Paks` (a prípadných starších kópií v `Saved\Paks`) |
| `--lang <kód>` | Zvolí zdrojový jazyk (predvolené: `en-US`, napr. `--lang de-DE`, `--lang fr-FR`) |
| `--list-langs` | Vypíše všetky dostupné jazyky nájdené v hre |
| `--no-fonts` | Preskočí opravu UI fontov |
| `--no-install` | Uloží `z_StateOfDecay2_SK_P.pak` vedľa nástroja namiesto inštalácie |
| `--make-package` | Vytvorí aj priečinok `BALICEK_NA_ZDIELANIE` s návodom |
| `--no-pause` | Po dokončení nečaká na stlačenie Enter |

## Poďakovanie

- **PyInstaller** — zabalenie nástroja do jedného spustiteľného `.exe` súboru
- Komunita **State of Decay 2** — dokumentácia formátu `.pak` (`0x00010003`) a `.locres`
