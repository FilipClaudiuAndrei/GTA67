# Spice Rush: strategia pentru concurs (design, 2026-12-05)

Rezultatul brainstormului cu Ancusi din 5 decembrie. E document de design, nu cod. Codul și rulările țin de thread-ul „Prepare spicebot for competition”.

## De ce
Concursul are 3 jocuri, pe 3 hărți diferite, contra a 20 de boți reali. Tunarea din night1 a câștigat doar 0,3–0,5 locuri contra boților puternici, iar cel mai mult contează ce magazine câștigi și cât plătești pe ele. Câștigul real vine deci din decizii de licitație și din adaptarea la rivali, nu din tunarea unor parametri ficși.

## Ținte
- **Țintă:** loc sigur în top în toate 3 jocurile. Preferăm trei jocuri bune unui joc genial și unuia ratat.
- **Nu urmărim:** locul 1 cu orice risc, și nici generatorul de hărți aleatoare (amânat de Ancusi, poate mai aproape de concurs).
- **Ce ar însemna eșec:** un joc fără niciun magazin (DNQ), cash-ul terminat pe licitație fără bani de stoc, orice cifră hardcodată de pe harta Default.

## Ce știm (confirmat)
20 de echipe, 40 de magazine pe hartă, 100k cash la start, ~500 ticks, licitație secvențială. Scorurile celor 3 jocuri se adună (Ancusi). Manualul (linia 131) grupează însă întâi după cea mai proastă clasificare, deci DNQ trebuie evitat. Magazinele valorează 0 la scor. Contractele se plătesc integral la semnare. La livrare, contractele din coadă intră în ordinea prețului oferit, iar un contract ACTIVE nu poate fi dat afară. Nu știm încă: dacă limita de 2 magazine pe echipă rămâne și dacă prețurile rivalilor sunt publice (publicStoreVisibility).

## Regula de bază: nimic hardcodat
Toate valorile se calculează la runtime din `/game/state` (auctionSettings, zones[].storeIds, playingTicks), `/stores/{id}`, `/suppliers`, zone-stats și leaderboard. Constantele de tuning sunt doar rapoarte sau flaguri.

## 1. Licitația (abordare aleasă: hibrid)
Am cântărit trei variante: (1) plătim după valoarea absolută estimată, care pe o hartă nouă poate greși; (2) răbdare totală, adică licităm doar spre final, ieftin, dar luăm ce rămâne și riscăm DNQ dacă și alții așteaptă; (3) hibrid. **Am ales 3.**

- **Valoare relativă, nu în bani.** scor(s) = Σ peste zonele lui s din (populația zonei / nr. magazine din zonă, din storeIds), ajustat după raft. Îl împărțim la media hărții. Erorile care țin de hartă (cerere, k, prețuri) afectează toate magazinele la fel și se anulează.
- **Nu credem estimările extreme.** Tragem scorul spre 1 (media), ca un magazin „de 3 ori mai bun” să conteze cam de 2 ori.
- **Plafon = fracție din bugetul de licitație**, crescătoare cu scorul relativ. Bugetul de licitație e cash − rezerva de stoc (secțiunea 2).
- **Primul magazin:** îl căutăm devreme, printre magazinele de top. Dacă trece ~1/3 din runde fără să fi câștigat ceva, plafonul crește treptat. Asta e protecția anti-DNQ.
- **Al doilea magazin:** cu răbdare, ieftin. Dacă limita e 2/echipă, spre final concurează tot mai puține echipe.
- **Învățăm din piață:** după fiecare rundă închisă, comparăm cât s-a plătit cu scorul relativ al magazinului și scalăm plafonul după ce plătesc rivalii.
- **Momentul ofertei:** rămâne logica p2_r021 (ultimele ~7% din rundă, pași mari), plus îmbunătățirea deja planificată: licitare declanșată de evenimente și o ultimă ofertă înainte de deadline.

## 2. Rezerva de cash pentru stoc
- rezervă = Σ peste magazinele noastre din raft × prețul de listă al celui mai ieftin furnizor care mai are capacitate × durata primului contract (fracție din playingTicks), plus o marjă pentru oferte peste listă.
- Licitația folosește doar ce rămâne. Dacă primul magazin a fost scump, plafonul pentru al doilea scade automat.
- Pentru al doilea magazin putem coborî sub rezervă, dar păstrăm cel puțin ~jumătate din ea. Raportul e parametru de tuning. Motivul: două magazine aduc aproape dublu, iar banii se înmulțesc de câteva ori în joc (~8x în night1).

## 3. Jocul după licitație: bot adaptiv („termostat”)
Botul nu alege o strategie fixă. Observă jocul și reglează fiecare decizie cu un buclă de feedback.

Ce observă (public): ocuparea furnizorilor (usedCapacity), cât stau contractele noastre în coadă, cash-ul și încasările fiecărui rival (leaderboard), ratingul și proprietarul fiecărui magazin (zone-stats), propriul delta de rating, din care deducem prețul mediu din zonă. Prețurile rivalilor le citim doar dacă sunt publice.

Bucle:
- **Prima ofertă la furnizor:** contractele stau la coadă → +un pas peste listă sau trecem la alt furnizor. Intră imediat → coborâm spre listă. Premiumul e plafonat de marjă (vindem la ~2× cost).
- **Momentul și durata contractelor:** rivalii ocupă capacitatea devreme (scădere mare de cash în tick 1, usedCapacity urcă brusc) → semnăm din tick 1, cât de lung permite rezerva. Ca să nu fim dați afară, contractele active se păstrează. Nimeni nu se grăbește → contracte mai scurte, cash liber.
- **Împărțirea comenzilor:** când un furnizor e aproape plin, comanda se împarte în bucăți care încap în capacitatea rămasă, la mai mulți furnizori.
- **Prețul de vânzare:** ratingul scade din cauza prețului → coborâm. Stoc puțin și rating bun → urcăm. Prețul reacționează amortizat (deja în planul de îmbunătățiri, item 6).
- **Limită fixă:** stocul de la final plus livrările active nu trec niciodată de raft, pentru că surplusul se aruncă.

Baza din cod: profiler.go (profilul rivalilor la licitație) și hedge-ul pe prețurile rivalilor. Le extindem la furnizori și la prețuri.

## 3b. Ideea noastră: contra mulțimii (accent stabilit cu Ancusi, 12:22)
Mulți rivali folosesc probabil Claude și vor ajunge la aceleași idei: aceleași magazine de top, licitat în ultima secundă, cel mai ieftin furnizor din tick 1.
- **Accent: licitație contrarian.** Nu ne batem pe magazinele pe care le vrea toată lumea. Alegem după raportul scor relativ / preț așteptat, iar prețul așteptat îl estimăm din ce s-a plătit în rundele anterioare. Lăsăm rivalii să plătească prea mult pe magazinele de top (în licitațiile secvențiale cu buget limitat, prețurile tind să scadă spre final).
- **Bonus: câștigăm coada la furnizori în tick 1.** Când vedem înghesuială, oferim puțin peste listă ca să intrăm primii (lecția din TAC SCM 2003, unde toată lumea a comandat masiv din ziua 0).
- **Timing la milisecundă:** măsurăm RTT, ultima ofertă pleacă la deadline − RTT − o marjă, nu irosim cooldown-ul și reacționăm la evenimentul `tick`, nu pe timer.
- Toate trei sunt flaguri. League-ul de diseară decide cu cifre.

## 3c. Adaptabilitate (partea cea mai importantă pentru Ancusi)
Motivul: dacă toți rivalii au idei asemănătoare, un bot fix se bate cap în cap cu ei. Unul adaptiv vede ce face mulțimea și se mută unde nu e nimeni.

Trei niveluri:
1. **Reacție la situație:** buclele „termostat” din secțiunea 3.
2. **Fișă pe fiecare rival, în timpul jocului:** cât plătește la licitație, cum licitează (devreme/sniper), dacă vinde ieftin, dacă cumpără masiv de la furnizori (scădere de cash + usedCapacity). Răspunsul se dă pe rival, mai ales în zonele comune. Exemplu: cu un rival care taie prețul dar are stoc puțin nu intrăm în război de prețuri, îl așteptăm să rămână fără marfă. Baza: profiler.go.
3. **Memorie între cele 3 jocuri:** echipele sunt aceleași, doar harta diferă. Fișele se salvează după numele echipei și se încarcă din primul tick al jocului următor (baza: flagul `--memory`).

Avantaje concrete din reguli, pe care probabil puțini le vor folosi:
- **Bugetul exact al rivalilor:** cash-ul fiecărei echipe (leaderboard) și cine a câștigat ce ne spun, în rundele de final, cine mai poate licita și cu cât. Oferim cu 1 peste cel mai bogat rival rămas care mai e sub limită. DE VERIFICAT: dacă leaderboard-ul cu balance se poate citi în faza AUCTION.
- **Zone în care suntem singuri:** termenul de preț din rating se aplică doar cu ≥2 vânzători, deci acolo putem urca prețul fără penalizare de rating.
- **Contracte lungi cu risc mic:** un contract ACTIVE nu poate fi dat afară, iar dacă îl anulăm primim înapoi exact cât valorează.
- **Resturi de capacitate:** contracte mici care încap acolo unde cele mari nu mai încap.
- **Final:** stocul se socotește la prețul celui mai ieftin furnizor, deci spre final oprim cumpărăturile și golim rafturile.

## 4. Testare
- **Diseară (Ancusi a confirmat ora):** league run 2 pe PC-ul lui Ancusi, cu 20 de locuri, o hartă cu 40 de magazine făcută de mână (nu generator) și codul nou. Comparăm cu p2_r021.
- Mai târziu, mai aproape de concurs: mai multe hărți, pentru a verifica cât de bine prezice scorul relativ profitul real pe magazin.

## Ce rămâne la latitudinea celui care implementează
Pașii exacți ai buclelor, formele curbelor de plafon, pragul „~1/3 din runde”, valorile inițiale ale rapoartelor. Toate trebuie expuse ca parametri, ca să poată fi tunate în league.

## Împărțirea muncii (Ancusi, 12:29: 4 lucrători; o face thread-ul de cod)
Aprobat de Ancusi la 12:29. Lucrătorii sunt Claude, Codex 1, Codex 2 și Antigravity, fără Gemini. Împărțirea exactă pe task-uri o decide thread-ul „Prepare spicebot for competition”. Sugestie:
- Claude: licitația (secțiunile 1, 2, 3b la licitație, bugetul rivalilor din 3c), plus memoria între jocuri.
- Codex 1: furnizorii (secțiunea 3: oferta peste listă, câștigarea cozii în tick 1, spargerea comenzilor, durata contractelor, items 3 și 4 din handoff).
- Codex 2: prețurile și fișa pe rival pentru prețuri și furnizori (secțiunea 3 la prețuri, 3c nivelul 2, zonele în care suntem singuri).
- Antigravity: harta de 40 de magazine, 20 de locuri în tools/ și league run 2 diseară, plus review încrucișat.
