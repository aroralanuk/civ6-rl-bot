# Teacher orders through the learner menu

**Teacher fidelity failed** in A full, A fog, C fog. The comparison measures menu constraints and execution together.

Runner commit `dac37d07701601445a3973df41c94cad6af4458b`, binary `529c497d6fd247f3`, CIVVIS `0e087d42e7e21ccba2bf941a528bf305fc9da50f`, contract `civvis-rl/2`. These reruns use the automatic policy orders introduced in `b44471b`. The December 12 recordings in `d50eca2` used the earlier menu.

A is RandomAI at 100 turns. B and C are BasicAI at 100 and 250 turns. D repeats C on 200 calibration maps. A–C reuse the same 50 development maps. Full and fog denote omniscient and fog-aware teachers. Both seats are included. Paired records are available for [A](ttm_random.jsonl), [B](ttm_basic_t100.jsonl), [C](ttm_basic_t250.jsonl), [D](ttm_basic_t250_cal200.jsonl).

## Win-rate verdicts

Wins are native → through-menu. The registered comparison uses CIVVIS winners. The military column separately counts the teacher’s military-capital wins (verdict 0). Differences are through-menu minus native in percentage points. PASS requires the entire map-clustered 95% interval strictly inside ±10 points. FAIL requires the interval entirely at or beyond either margin. Other results are INCONCLUSIVE. B is diagnostic only. Calibration cannot reverse a development failure.

| Study | Pairs | CIVVIS wins | Military wins | Difference [95% CI] (pp) | Sign-flip p | Verdict |
| --- | --- | --- | --- | --- | --- | --- |
| A full | 600 | 335 → 109 | 321 → 102 | -37.667 [-43.333, -32.167] | 0.00010 | FAIL |
| A fog | 600 | 367 → 173 | 358 → 167 | -32.333 [-37.000, -27.667] | 0.00010 | FAIL |
| B full | 100 | 0 → 0 | 0 → 0 | +0.000 [+0.000, +0.000] | 1.00000 | DIAGNOSTIC |
| B fog | 100 | 2 → 0 | 2 → 0 | -2.000 [-5.000, +0.000] | 0.50935 | DIAGNOSTIC |
| C full | 100 | 12 → 0 | 9 → 0 | -12.000 [-18.000, -6.000] | 0.00080 | INCONCLUSIVE |
| C fog | 100 | 18 → 1 | 14 → 1 | -17.000 [-24.000, -10.000] | 0.00010 | FAIL |
| D full | 400 | 29 → 0 | 26 → 0 | -7.250 [-9.750, -5.000] | 0.00010 | PASS |
| D fog | 400 | 49 → 3 | 43 → 3 | -11.500 [-15.000, -8.250] | 0.00010 | INCONCLUSIVE |

**C full** — WARNING: zero menu wins would still yield INCONCLUSIVE with these native wins (95% CI [-18.000, -6.000] pp). This study cannot FAIL for lost wins.

**D full** — WARNING: zero menu wins would still yield PASS with these native wins (95% CI [-9.750, -5.000] pp). This study cannot FAIL for lost wins.

**D fog** — WARNING: zero menu wins would still yield INCONCLUSIVE with these native wins (95% CI [-15.500, -9.250] pp). This study cannot FAIL for lost wins.

A PASS alone does not establish a capable policy. Intervals use 10,000 bootstrap resamples of whole maps with seed 0. Sign flips are paired by map. Study A uses six salts per seat, but XOR seeding gives only 54 distinct opponent RNG inputs across 600 pairs per mode. These are reused study maps, so the results do not establish unseen-map performance.

## BasicAI at 100 turns

Changes in the teacher’s lead over the rival are through-menu minus native, with 95% map intervals. A score warning means the upper bound falls below −15% of native mean score. It has no effect on the win-rate gate.

| Study | Score lead | Threshold | Score diagnostic | City lead | Power lead |
| --- | --- | --- | --- | --- | --- |
| B full | -220.53 [-241.44, -200.00] | -62.685 | WARNING | -1.00 [-1.38, -0.64] | -159.91 [-194.93, -126.73] |
| B fog | -224.27 [-246.33, -203.14] | -61.319 | WARNING | -0.94 [-1.23, -0.67] | -110.26 [-136.61, -84.03] |

## Orders executed / requested

A dash means the teacher never requested the order. The denominator includes the remaining orders after an earlier divergence ended the turn. A logged EndTurn counts as missed if the environment already advanced. A synthetic fallback never counts as a teacher order. An expanded MoveTo counts as covered if the unit reached its target on the returned board.

| Study | Covered | MoveTo requests / progress / arrivals | Decisions per turn | Refusals / decisions |
| --- | --- | --- | --- | --- |
| A full | 43.21% | 16719 / 13790 / 13658 | 13.815 | 0 / 805104 |
| A fog | 36.22% | 16942 / 13879 / 13765 | 13.653 | 0 / 782947 |
| B full | 45.90% | 2589 / 2226 / 2195 | 12.702 | 0 / 126841 |
| B fog | 38.55% | 2845 / 2404 / 2385 | 12.963 | 0 / 129471 |
| C full | 33.31% | 8231 / 3365 / 3151 | 14.569 | 0 / 345224 |
| C fog | 26.26% | 8644 / 3448 / 3267 | 15.017 | 65 / 347818 |
| D full | 32.93% | 30822 / 13142 / 12297 | 14.589 | 7 / 1382048 |
| D fog | 26.07% | 38543 / 13293 / 12511 | 15.333 | 11 / 1462291 |

| Action | A full | A fog | B full | B fog | C full | C fog | D full | D fog |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| move | 580980/645231 | 549945/644164 | 93500/106635 | 94372/113357 | 259036/333030 | 255719/371763 | 1032045/1337236 | 1067575/1550767 |
| slot_policy | 0/119981 | 0/203126 | 0/25489 | 0/37978 | 0/119515 | 0/183452 | 0/482110 | 0/775153 |
| promote_governor | 0/86681 | 0/86432 | 0/12013 | 0/12024 | 0/85261 | 0/88291 | 0/347472 | 0/389785 |
| unslot_policy | 0/46912 | 0/72920 | 0/9615 | 0/14167 | 0/56436 | 0/106916 | 0/228552 | 0/454887 |
| buy_building | 0/85370 | 0/106779 | 0/16565 | 0/21029 | 0/50507 | 0/80244 | 0/204722 | 0/356676 |
| fortify | 60025/66036 | 66882/172342 | 6966/7512 | 8336/26267 | 21214/27165 | 25731/79192 | 84378/110602 | 113284/342464 |
| trade_route | 0/51134 | 0/46019 | 0/9317 | 0/9024 | 0/55258 | 0/58597 | 0/227409 | 0/236055 |
| appoint_governor | 0/68877 | 0/67570 | 0/11582 | 0/11553 | 0/40489 | 0/40571 | 0/165180 | 0/171830 |
| reject_deal | 0/248577 | 0/238318 | 0/82 | 0/421 | 0/226 | 0/949 | 0/587 | 0/3582 |
| produce | 35720/61539 | 35501/63377 | 6097/9715 | 6538/11044 | 13825/27747 | 16081/31635 | 57634/117473 | 69766/129958 |
| buy | 0/31589 | 0/54936 | 0/4079 | 0/7680 | 0/20608 | 0/42619 | 0/87061 | 0/188968 |
| end_turn | 55745/58166 | 54333/57177 | 9667/9986 | 9626/9988 | 23373/23696 | 22793/23160 | 93445/94732 | 93870/95367 |
| government | 0/43437 | 0/37246 | 0/9200 | 0/6735 | 0/22999 | 0/20875 | 0/91998 | 0/86489 |
| choose_pantheon | 0/36432 | 0/35026 | 0/6607 | 0/6699 | 0/20355 | 0/19758 | 0/81291 | 0/81757 |
| choose_dedication | 0/35240 | 0/34372 | 0/6134 | 0/6154 | 0/20307 | 0/19563 | 0/80652 | 0/81536 |
| found_religion | 0/27464 | 0/27040 | 0/5690 | 0/5956 | 0/18581 | 0/18519 | 0/75849 | 0/77496 |
| repair_improvement | 0/23424 | 0/27015 | 0/3583 | 0/4275 | 0/14051 | 0/16961 | 0/58596 | 0/63859 |
| buy_plot | 0/18075 | 0/68734 | 0/1926 | 0/11270 | 0/2309 | 0/16575 | 0/8161 | 0/63251 |
| move_to | 13658/16719 | 13765/16942 | 2195/2589 | 2385/2845 | 3151/8231 | 3267/8644 | 12297/30822 | 12511/38543 |
| congress_vote | 0/6724 | 0/6447 | 0/1196 | 0/1213 | 0/10468 | 0/10091 | 0/41817 | 0/42350 |
| link_units | 0/6900 | 0/7058 | 0/1365 | 0/1168 | 0/8975 | 0/8818 | 0/35858 | 0/40485 |
| improve | 14037/15553 | 13576/16128 | 1954/2392 | 1948/2376 | 3315/5274 | 3224/5500 | 13265/21677 | 13675/22574 |
| assign_spy | – | – | – | – | 0/7095 | 0/8795 | 0/29145 | 0/40924 |
| propose_deal | 0/238 | 0/294 | 0/980 | 0/903 | 0/7936 | 0/7306 | 0/34261 | 0/32967 |
| combine_units | – | – | – | – | 0/6185 | 0/9040 | 0/25377 | 0/37133 |
| research | 13138/13138 | 12673/12673 | 2187/2187 | 2086/2086 | 4107/4107 | 3966/4020 | 16593/16637 | 16308/16308 |
| city_strike | 811/811 | 386/386 | 319/319 | 123/123 | 6519/6520 | 5750/5756 | 28181/28186 | 27133/27206 |
| ranged | 5711/5979 | 8922/9096 | 589/663 | 714/775 | 3787/4215 | 4099/4701 | 16759/18326 | 17968/21737 |
| civic | 12083/12083 | 11824/11824 | 1987/1987 | 1991/1991 | 3369/3369 | 3367/3419 | 13667/13711 | 14141/14141 |
| accept_deal | 0/5092 | 0/2363 | 0/2589 | 0/2103 | 0/5254 | 0/4366 | 0/20322 | 0/17486 |
| spread | 0/1098 | 0/2103 | 0/215 | 0/508 | 0/2754 | 0/5705 | 0/12865 | 0/23999 |
| patronize_great_person | 0/3153 | 0/2853 | 0/628 | 0/540 | 0/3236 | 0/4622 | 0/12412 | 0/18440 |
| condemn_heretic | 0/198 | 0/213 | 0/92 | 0/60 | 0/3246 | 0/3077 | 0/13462 | 0/15280 |
| upgrade_unit | 4772/4968 | 4186/4332 | 588/634 | 487/492 | 1460/1640 | 1350/1719 | 5819/6695 | 5859/7559 |
| recruit_great_person | 0/1243 | 0/7725 | 0/138 | 0/972 | 0/380 | 0/2283 | 0/1586 | 0/10652 |
| attack | 4217/4254 | 5842/5888 | 157/166 | 183/210 | 414/698 | 731/1418 | 1646/3339 | 3314/7295 |
| send_delegation | 0/1545 | 0/1074 | 0/842 | 0/568 | 0/1299 | 0/840 | 0/5014 | 0/3357 |
| denounce | 0/3605 | 0/5093 | 0/107 | 0/259 | 0/236 | 0/793 | 0/514 | 0/3158 |
| promote | 1365/1520 | 2157/2280 | 138/141 | 157/157 | 630/630 | 661/705 | 2475/2490 | 2916/2926 |
| found_city | 2540/2540 | 2585/2586 | 419/419 | 420/421 | 490/500 | 468/470 | 1902/1913 | 1859/1897 |
| spy_mission | – | – | – | – | 0/1687 | 0/23 | 0/7237 | 0/576 |
| reassign_governor | 0/507 | 0/658 | 0/306 | 0/134 | 0/1004 | 0/455 | 0/3503 | 0/1794 |
| trade | 0/247 | 0/53 | 0/493 | 0/101 | 0/811 | 0/174 | 0/2972 | 0/741 |
| unlink_units | 0/178 | 0/356 | 0/20 | 0/48 | 0/257 | 0/334 | 0/927 | 0/1473 |
| send_embassy | – | – | – | – | 0/305 | 0/177 | 0/1169 | 0/772 |
| pillage | 21/21 | 50/52 | 23/35 | 45/45 | 65/67 | 150/155 | 203/212 | 405/425 |
| keep_city | 62/167 | 89/262 | 1/1 | 2/2 | 4/4 | 4/6 | 8/9 | 11/16 |
| declare_war | 17/17 | 48/48 | 12/12 | 23/23 | 14/14 | 22/22 | 61/61 | 80/80 |
| coastal_raid | – | – | – | – | 0/24 | 0/11 | 0/47 | 0/33 |
| encampment_strike | 0/36 | 0/14 | 0/1 | – | – | – | – | 0/5 |
| raze_city | 1/1 | 2/2 | – | – | – | – | – | 2/2 |

## Requested production items

These counts include the teacher’s unexecuted orders.

| Item | A full | A fog | B full | B fog | C full | C fog | D full | D fog |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| district:entertainment_complex | 7263 | 7472 | 646 | 814 | 5823 | 6008 | 25769 | 19417 |
| district:campus | 6122 | 6441 | 957 | 1202 | 2777 | 2185 | 11286 | 9861 |
| district:theater_square | 9811 | 9670 | 896 | 837 | 1166 | 1032 | 5451 | 5032 |
| unit:builder | 5163 | 5301 | 781 | 793 | 1301 | 1402 | 5249 | 5806 |
| district:holy_site | 3783 | 3936 | 582 | 711 | 480 | 433 | 2086 | 1901 |
| wonder:mahabodhi_temple | 303 | 380 | 105 | 297 | 1173 | 1787 | 3981 | 5319 |
| district:commercial_hub | 1229 | 1094 | 259 | 198 | 959 | 1066 | 4132 | 3523 |
| building:granary | 2172 | 2482 | 366 | 443 | 424 | 570 | 1694 | 2262 |
| unit:trader | 1472 | 1500 | 266 | 316 | 535 | 741 | 2106 | 2815 |
| project:commercial_hub_investment | 205 | 186 | 52 | 33 | 836 | 723 | 3524 | 4118 |
| unit:settler | 2109 | 2065 | 356 | 360 | 497 | 471 | 1754 | 1858 |
| project:industrial_zone_logistics | 0 | 2 | 3 | 3 | 581 | 743 | 3252 | 4332 |
| building:temple | 1897 | 1433 | 746 | 375 | 660 | 348 | 1983 | 1455 |
| district:harbor | 817 | 567 | 248 | 288 | 670 | 477 | 3171 | 2221 |
| project:campus_research_grants | 208 | 226 | 93 | 37 | 686 | 887 | 2823 | 3426 |
| building:walls | 1570 | 1586 | 281 | 269 | 369 | 422 | 1470 | 1744 |
| repair:district | 832 | 846 | 147 | 174 | 547 | 507 | 1965 | 2056 |
| building:university | 345 | 372 | 94 | 231 | 497 | 584 | 2281 | 2631 |
| unit:slinger | 1696 | 1837 | 284 | 260 | 247 | 274 | 985 | 1101 |
| building:amphitheater | 1442 | 1583 | 143 | 319 | 175 | 410 | 686 | 1799 |
| unit:scout | 1422 | 1610 | 248 | 293 | 222 | 287 | 919 | 1103 |
| building:library | 644 | 475 | 171 | 169 | 292 | 436 | 1281 | 1842 |
| building:shrine | 1349 | 1364 | 207 | 285 | 180 | 220 | 708 | 930 |
| project:theater_square_festival | 960 | 1256 | 169 | 194 | 119 | 254 | 764 | 1180 |
| project:holy_site_prayers | 918 | 985 | 200 | 235 | 182 | 193 | 754 | 790 |
| unit:galley | 898 | 921 | 159 | 150 | 150 | 222 | 682 | 980 |
| district:industrial_zone | 24 | 18 | 15 | 12 | 335 | 166 | 2549 | 754 |
| building:art_museum | 6 | 1 | 1 | 0 | 152 | 520 | 826 | 2268 |
| building:market | 422 | 413 | 81 | 72 | 206 | 306 | 780 | 1411 |
| wonder:great_library | 395 | 499 | 59 | 152 | 145 | 298 | 551 | 1533 |
| building:water_mill | 738 | 948 | 88 | 128 | 95 | 157 | 457 | 793 |
| building:lighthouse | 261 | 168 | 73 | 102 | 189 | 284 | 696 | 1190 |
| project:harbor_shipping | 25 | 9 | 15 | 6 | 267 | 328 | 819 | 1481 |
| building:bank | 6 | 0 | 5 | 0 | 172 | 331 | 662 | 1479 |
| building:medieval_walls | 59 | 36 | 1 | 0 | 186 | 296 | 695 | 1313 |
| unit:skirmisher | 34 | 48 | 21 | 78 | 135 | 324 | 575 | 1288 |
| wonder:kotoku_in | 68 | 40 | 27 | 64 | 440 | 112 | 1015 | 578 |
| district:bath | 290 | 289 | 78 | 56 | 121 | 133 | 568 | 629 |
| building:workshop | 9 | 10 | 2 | 4 | 114 | 217 | 647 | 1103 |
| unit:quadrireme | 202 | 231 | 46 | 51 | 102 | 119 | 487 | 685 |
| unit:spy | 0 | 1 | 0 | 0 | 168 | 177 | 700 | 858 |
| unit:pike_and_shot | 0 | 0 | 0 | 0 | 99 | 184 | 645 | 942 |
| district:government_plaza | 368 | 413 | 58 | 45 | 76 | 103 | 369 | 427 |
| unit:field_cannon | 0 | 0 | 0 | 0 | 82 | 203 | 565 | 975 |
| unit:siege_tower | 112 | 121 | 17 | 30 | 85 | 180 | 561 | 693 |
| building:research_lab | 0 | 0 | 0 | 0 | 144 | 174 | 742 | 733 |
| wonder:oracle | 383 | 423 | 64 | 86 | 72 | 87 | 280 | 398 |
| unit:catapult | 213 | 275 | 36 | 51 | 50 | 135 | 300 | 447 |
| unit:caravel | 1 | 0 | 3 | 2 | 125 | 160 | 523 | 628 |
| building:renaissance_walls | 0 | 0 | 0 | 0 | 116 | 139 | 448 | 687 |
| building:stock_exchange | 0 | 0 | 0 | 0 | 114 | 139 | 397 | 737 |
| unit:archer | 81 | 133 | 32 | 127 | 36 | 132 | 228 | 551 |
| wonder:hanging_gardens | 318 | 389 | 32 | 57 | 41 | 53 | 164 | 248 |
| building:sewer | 2 | 0 | 0 | 0 | 129 | 135 | 409 | 623 |
| unit:trebuchet | 0 | 2 | 0 | 1 | 84 | 119 | 421 | 592 |
| unit:spearman | 132 | 174 | 39 | 51 | 56 | 101 | 254 | 389 |
| unit:crossbowman | 31 | 32 | 0 | 3 | 89 | 117 | 330 | 560 |
| building:ancestral_hall | 252 | 360 | 10 | 18 | 26 | 49 | 97 | 284 |
| building:archaeological_museum | 11 | 4 | 0 | 0 | 56 | 144 | 262 | 604 |
| repair:shrine | 148 | 225 | 30 | 53 | 65 | 60 | 243 | 255 |
| wonder:hagia_sophia | 6 | 0 | 25 | 16 | 30 | 99 | 327 | 509 |
| unit:medic | 1 | 0 | 0 | 0 | 91 | 77 | 400 | 378 |
| repair:library | 19 | 9 | 18 | 5 | 97 | 78 | 366 | 324 |
| repair:workshop | 1 | 0 | 0 | 0 | 65 | 97 | 356 | 396 |
| unit:horseman | 46 | 104 | 22 | 32 | 33 | 94 | 224 | 348 |
| wonder:pyramids | 165 | 174 | 25 | 40 | 32 | 51 | 134 | 183 |
| wonder:university_of_sankore | 0 | 0 | 0 | 0 | 31 | 98 | 52 | 597 |
| unit:cuirassier | 0 | 0 | 0 | 0 | 63 | 78 | 235 | 399 |
| unit:legion | 113 | 185 | 39 | 39 | 23 | 53 | 135 | 180 |
| unit:man_at_arms | 19 | 35 | 9 | 18 | 45 | 89 | 185 | 362 |
| building:foreign_ministry | 189 | 276 | 6 | 6 | 14 | 31 | 59 | 176 |
| unit:battering_ram | 83 | 51 | 54 | 34 | 46 | 43 | 216 | 201 |
| wonder:temple_artemis | 163 | 195 | 18 | 41 | 24 | 38 | 96 | 148 |
| wonder:great_lighthouse | 39 | 8 | 8 | 32 | 34 | 69 | 114 | 341 |
| repair:temple | 76 | 110 | 18 | 34 | 37 | 43 | 124 | 200 |
| wonder:meenakshi_temple | 26 | 16 | 18 | 18 | 42 | 46 | 150 | 304 |
| unit:bombard | 0 | 0 | 0 | 0 | 59 | 79 | 172 | 304 |
| wonder:etemenanki | 135 | 155 | 13 | 27 | 20 | 26 | 83 | 150 |
| wonder:apadana | 171 | 188 | 14 | 21 | 11 | 29 | 71 | 103 |
| unit:heavy_chariot | 48 | 81 | 28 | 19 | 15 | 36 | 130 | 230 |
| building:shipyard | 0 | 0 | 0 | 0 | 28 | 77 | 124 | 348 |
| building:national_history_museum | 159 | 174 | 3 | 6 | 14 | 23 | 61 | 135 |
| repair:amphitheater | 115 | 70 | 9 | 11 | 43 | 43 | 100 | 153 |
| wonder:mausoleum_at_halicarnassus | 13 | 9 | 9 | 12 | 37 | 58 | 138 | 217 |
| wonder:st_basils_cathedral | 2 | 0 | 0 | 0 | 36 | 61 | 135 | 259 |
| repair:market | 13 | 15 | 7 | 0 | 45 | 52 | 185 | 173 |
| repair:lighthouse | 3 | 1 | 1 | 0 | 53 | 30 | 206 | 166 |
| unit:warrior | 124 | 131 | 20 | 24 | 13 | 18 | 45 | 84 |
| wonder:great_bath | 67 | 68 | 7 | 11 | 21 | 32 | 91 | 144 |
| wonder:angkor_wat | 2 | 1 | 1 | 0 | 25 | 44 | 130 | 201 |
| unit:at_crew | 0 | 0 | 0 | 0 | 50 | 17 | 128 | 193 |
| district:diplomatic_quarter | 16 | 9 | 6 | 1 | 30 | 35 | 129 | 153 |
| wonder:machu_picchu | 38 | 38 | 2 | 1 | 27 | 27 | 94 | 142 |
| wonder:mont_st_michel | 0 | 0 | 0 | 0 | 24 | 43 | 95 | 190 |
| repair:university | 0 | 0 | 1 | 0 | 45 | 31 | 151 | 116 |
| wonder:kilwa_kisiwani | 48 | 51 | 3 | 4 | 15 | 27 | 57 | 132 |
| wonder:stonehenge | 61 | 59 | 9 | 18 | 12 | 14 | 63 | 96 |
| wonder:colossus | 2 | 1 | 2 | 0 | 24 | 32 | 84 | 160 |
| wonder:chichen_itza | 21 | 21 | 3 | 10 | 14 | 29 | 53 | 150 |
| wonder:jebel_barkal | 17 | 10 | 7 | 7 | 18 | 28 | 86 | 126 |
| building:broadcast_center | 0 | 0 | 0 | 0 | 24 | 55 | 111 | 108 |
| building:seaport | 0 | 0 | 0 | 0 | 14 | 60 | 50 | 172 |
| unit:cavalry | 0 | 0 | 0 | 0 | 7 | 27 | 115 | 137 |
| wonder:casa_de_contratacion | 0 | 0 | 0 | 0 | 15 | 30 | 79 | 160 |
| unit:ranger | 0 | 0 | 0 | 0 | 1 | 45 | 79 | 147 |
| wonder:petra | 3 | 9 | 3 | 13 | 15 | 25 | 62 | 118 |
| building:factory | 0 | 0 | 0 | 0 | 18 | 34 | 58 | 127 |
| unit:musketman | 0 | 0 | 0 | 0 | 22 | 32 | 55 | 123 |
| unit:pikeman | 0 | 0 | 0 | 3 | 10 | 34 | 59 | 124 |
| wonder:oxford_university | 0 | 0 | 0 | 0 | 29 | 28 | 19 | 133 |
| building:coal_power_plant | 0 | 0 | 0 | 0 | 3 | 34 | 9 | 142 |
| repair:bank | 0 | 0 | 0 | 0 | 22 | 25 | 78 | 59 |
| wonder:huey_teocalli | 0 | 0 | 0 | 0 | 13 | 22 | 52 | 88 |
| unit:knight | 0 | 0 | 0 | 0 | 20 | 26 | 55 | 68 |
| unit:privateer | 0 | 0 | 0 | 0 | 6 | 23 | 47 | 66 |
| wonder:bolshoi_theatre | 0 | 0 | 0 | 0 | 7 | 25 | 26 | 80 |
| wonder:torre_de_belem | 0 | 0 | 0 | 0 | 4 | 12 | 39 | 74 |
| district:preserve | 61 | 52 | 1 | 0 | 0 | 1 | 3 | 7 |
| project:encampment_training | 51 | 44 | 4 | 0 | 0 | 1 | 3 | 22 |
| repair:ancestral_hall | 23 | 22 | 0 | 0 | 6 | 7 | 27 | 40 |
| wonder:taj_mahal | 0 | 0 | 0 | 0 | 12 | 14 | 31 | 68 |
| wonder:potala_palace | 0 | 0 | 0 | 0 | 8 | 5 | 39 | 67 |
| repair:art_museum | 0 | 0 | 0 | 0 | 18 | 15 | 29 | 55 |
| wonder:hermitage | 0 | 0 | 0 | 0 | 9 | 11 | 24 | 72 |
| district:encampment | 44 | 39 | 5 | 1 | 2 | 2 | 5 | 8 |
| wonder:orszaghaz | 0 | 0 | 0 | 0 | 8 | 5 | 33 | 60 |
| building:grove | 42 | 40 | 0 | 0 | 0 | 0 | 1 | 5 |
| district:dam | 0 | 0 | 0 | 0 | 5 | 8 | 35 | 36 |
| district:neighborhood | 0 | 0 | 0 | 0 | 5 | 11 | 18 | 48 |
| wonder:forbidden_city | 0 | 0 | 0 | 0 | 3 | 5 | 23 | 50 |
| building:barracks | 33 | 35 | 2 | 0 | 1 | 0 | 2 | 7 |
| unit:courser | 0 | 0 | 0 | 0 | 9 | 8 | 20 | 36 |
| unit:frigate | 0 | 0 | 0 | 0 | 10 | 3 | 20 | 40 |
| wonder:broadway | 0 | 0 | 0 | 0 | 3 | 14 | 11 | 44 |
| wonder:cristo_redentor | 0 | 0 | 0 | 0 | 5 | 6 | 11 | 50 |
| repair:foreign_ministry | 13 | 10 | 0 | 0 | 5 | 1 | 11 | 27 |
| unit:supply_convoy | 0 | 0 | 0 | 0 | 6 | 5 | 31 | 22 |
| wonder:statue_of_liberty | 0 | 0 | 0 | 0 | 4 | 1 | 23 | 36 |
| repair:archaeological_museum | 0 | 0 | 0 | 0 | 7 | 4 | 20 | 19 |
| repair:stock_exchange | 0 | 0 | 0 | 0 | 6 | 7 | 24 | 13 |
| unit:artillery | 0 | 0 | 0 | 0 | 8 | 9 | 11 | 22 |
| wonder:eiffel_tower | 0 | 0 | 0 | 0 | 1 | 9 | 17 | 22 |
| wonder:panama_canal | 0 | 0 | 0 | 0 | 4 | 7 | 5 | 31 |
| unit:observation_balloon | 0 | 0 | 0 | 0 | 5 | 8 | 10 | 23 |
| building:consulate | 3 | 3 | 1 | 0 | 3 | 4 | 16 | 15 |
| repair:shipyard | 0 | 0 | 0 | 0 | 8 | 3 | 15 | 19 |
| repair:national_history_museum | 3 | 6 | 0 | 0 | 4 | 1 | 9 | 20 |
| unit:line_infantry | 0 | 0 | 0 | 0 | 0 | 3 | 14 | 25 |
| wonder:big_ben | 0 | 0 | 0 | 0 | 5 | 1 | 13 | 23 |
| unit:machine_gun | 0 | 0 | 0 | 0 | 0 | 2 | 21 | 11 |
| unit:tank | 0 | 0 | 0 | 0 | 6 | 8 | 3 | 17 |
| building:arena | 6 | 4 | 0 | 2 | 1 | 9 | 3 | 7 |
| project:bread_and_circuses | 0 | 0 | 0 | 0 | 0 | 23 | 3 | 0 |
| wonder:venetian_arsenal | 0 | 0 | 0 | 0 | 0 | 3 | 13 | 10 |
| project:convert_reactor_to_coal | 0 | 0 | 0 | 0 | 4 | 1 | 1 | 19 |
| building:oil_power_plant | 0 | 0 | 0 | 0 | 14 | 0 | 5 | 4 |
| project:repair_outer_defenses | 9 | 0 | 0 | 0 | 1 | 0 | 6 | 6 |
| unit:spec_ops | 0 | 0 | 0 | 0 | 1 | 6 | 1 | 14 |
| repair:factory | 0 | 0 | 0 | 0 | 1 | 0 | 5 | 14 |
| building:armory | 10 | 5 | 0 | 0 | 0 | 0 | 1 | 1 |
| building:shopping_mall | 0 | 0 | 0 | 0 | 0 | 2 | 4 | 10 |
| building:chancery | 0 | 0 | 0 | 0 | 1 | 1 | 7 | 6 |
| wonder:ruhr_valley | 0 | 0 | 0 | 0 | 1 | 0 | 13 | 1 |
| building:food_market | 0 | 0 | 0 | 0 | 1 | 6 | 0 | 7 |
| repair:research_lab | 0 | 0 | 0 | 0 | 1 | 3 | 7 | 2 |
| project:manhattan_project | 0 | 0 | 0 | 0 | 0 | 0 | 5 | 7 |
| unit:ironclad | 0 | 0 | 0 | 0 | 4 | 0 | 2 | 5 |
| building:grand_masters_chapel | 2 | 2 | 0 | 1 | 0 | 1 | 1 | 2 |
| building:zoo | 0 | 0 | 0 | 0 | 2 | 2 | 2 | 3 |
| repair:barracks | 4 | 4 | 1 | 0 | 0 | 0 | 0 | 0 |
| unit:infantry | 0 | 0 | 0 | 0 | 0 | 7 | 0 | 2 |
| wonder:great_zimbabwe | 0 | 0 | 0 | 0 | 0 | 1 | 4 | 4 |
| repair:grove | 3 | 4 | 0 | 0 | 0 | 0 | 0 | 0 |
| unit:modern_at | 0 | 0 | 0 | 0 | 0 | 0 | 5 | 2 |
| wonder:golden_gate_bridge | 0 | 0 | 0 | 0 | 1 | 0 | 2 | 3 |
| building:flood_barrier | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 4 |
| building:military_academy | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 5 |
| project:repair_encampment | 1 | 0 | 0 | 0 | 0 | 1 | 0 | 3 |
| wonder:colosseum | 1 | 0 | 0 | 2 | 0 | 1 | 0 | 1 |
| project:convert_reactor_to_oil | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 4 |
| repair:broadcast_center | 0 | 0 | 0 | 0 | 0 | 1 | 3 | 0 |
| wonder:statue_of_zeus | 2 | 1 | 1 | 0 | 0 | 0 | 0 | 0 |
| formation:heavy_chariot:1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 3 |
| repair:arena | 1 | 0 | 0 | 0 | 2 | 0 | 0 | 0 |
| building:sanctuary | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 |
| repair:coal_power_plant | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 |
| repair:consulate | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 |
| repair:grand_masters_chapel | 1 | 0 | 0 | 0 | 0 | 1 | 0 | 0 |
| repair:seaport | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 1 |
| unit:drone | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 |
| wonder:alhambra | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 |
| building:hydroelectric_dam | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| formation:cavalry:1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| repair:chancery | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| repair:oil_power_plant | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| unit:battleship | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0 |
| unit:destroyer | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| wonder:terracotta_army | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

## Secondary win diagnostics

These calculations treat pairs as independent and ignore map clustering. Only the map intervals above determine the verdict.

| Study | Menu only | Native only | McNemar p | Tango 95% CI (pp) |
| --- | --- | --- | --- | --- |
| A full | 32 | 258 | 4.62e-45 | [-42.285, -32.927] |
| A fog | 28 | 222 | 1.195e-38 | [-36.792, -27.842] |
| B full | 0 | 0 | 1 | [-3.699, 3.699] |
| B fog | 0 | 2 | 0.5 | [-7.001, 1.773] |
| C full | 0 | 12 | 0.0004883 | [-19.812, -6.999] |
| C fog | 0 | 17 | 1.526e-05 | [-25.548, -10.894] |
| D full | 0 | 29 | 3.725e-09 | [-10.218, -5.095] |
| D fog | 3 | 49 | 1.043e-11 | [-15.169, -8.407] |

## Reproduction

See the [study commands](../scripts/ttm.md) to rerun the games. To regenerate this report from the committed records, run `python scripts/ttm_report.py results` from `civvis-rl`.
