# Teacher orders through the learner menu

A is Random at turn limit 100. B and C are Basic at limits 100 and 250. D repeats C on the 200 calibration maps. Full and fog denote omniscient and fog-honest teachers. Both seat orders are included. The underlying paired games are [A](ttm_random.jsonl), [B](ttm_basic_t100.jsonl), [C](ttm_basic_t250.jsonl), [D](ttm_basic_t250_cal200.jsonl).

## Orders executed / requested

A dash means the teacher never requested the order. The denominator includes the remaining orders when an earlier divergence has already ended the turn. An expanded MoveTo counts as covered if the unit reached its target on the returned board.

| Action | A full | A fog | B full | B fog | C full | C fog | D full | D fog |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| move | 580257/644545 | 548622/642491 | 93416/106623 | 94965/113766 | 256837/331216 | 259400/377403 | 1029730/1333902 | 1076923/1561617 |
| slot_policy | 0/121026 | 0/203827 | 0/25743 | 0/38247 | 0/119654 | 0/184216 | 0/483198 | 0/779983 |
| promote_governor | 0/86600 | 0/85941 | 0/12089 | 0/12084 | 0/85225 | 0/88273 | 0/348513 | 0/391930 |
| unslot_policy | 0/46779 | 0/72496 | 0/9671 | 0/14255 | 0/56441 | 0/107903 | 0/228590 | 0/458388 |
| buy_building | 0/85294 | 0/106689 | 0/16552 | 0/21004 | 0/51137 | 0/79530 | 0/204476 | 0/355261 |
| fortify | 59781/65763 | 66717/172016 | 6960/7505 | 8285/26399 | 21164/27135 | 25589/79225 | 84284/110596 | 114236/345222 |
| trade_route | 0/51098 | 0/45967 | 0/9305 | 0/8995 | 0/55776 | 0/58629 | 0/227529 | 0/237274 |
| appoint_governor | 0/68819 | 0/67469 | 0/11585 | 0/11551 | 0/40542 | 0/40619 | 0/165629 | 0/172114 |
| reject_deal | 0/248412 | 0/237967 | 0/72 | 0/427 | 0/259 | 0/1033 | 0/614 | 0/3621 |
| produce | 35696/61428 | 35543/63118 | 6058/9668 | 6551/11035 | 13862/27862 | 15983/32302 | 57673/117045 | 69824/129954 |
| buy | 0/31570 | 0/54946 | 0/4093 | 0/7669 | 0/20690 | 0/41602 | 0/87675 | 0/187461 |
| end_turn | 55727/55727 | 54286/54286 | 9667/9667 | 9626/9626 | 23358/23358 | 22723/22723 | 93668/93668 | 94039/94039 |
| government | 0/43433 | 0/37265 | 0/9200 | 0/6737 | 0/23001 | 0/20641 | 0/92210 | 0/86479 |
| choose_pantheon | 0/36414 | 0/34979 | 0/6607 | 0/6699 | 0/20340 | 0/19687 | 0/81513 | 0/81923 |
| choose_dedication | 0/35222 | 0/34325 | 0/6134 | 0/6154 | 0/20292 | 0/19540 | 0/80815 | 0/81908 |
| found_religion | 0/27457 | 0/26989 | 0/5690 | 0/5956 | 0/18567 | 0/18420 | 0/76116 | 0/77653 |
| repair_improvement | 0/23375 | 0/27091 | 0/3647 | 0/4289 | 0/14013 | 0/16596 | 0/58473 | 0/64535 |
| buy_plot | 0/18057 | 0/68676 | 0/1940 | 0/11256 | 0/2320 | 0/16752 | 0/8189 | 0/63484 |
| move_to | 13668/16697 | 13764/16916 | 2218/2613 | 2376/2831 | 3140/8164 | 3073/8517 | 12302/30702 | 12520/38790 |
| congress_vote | 0/6719 | 0/6444 | 0/1196 | 0/1213 | 0/10448 | 0/10029 | 0/41955 | 0/42445 |
| link_units | 0/6895 | 0/7088 | 0/1365 | 0/1143 | 0/8819 | 0/8603 | 0/35695 | 0/40364 |
| improve | 14034/15525 | 13569/16096 | 1952/2398 | 1954/2395 | 3295/5314 | 3257/5522 | 13291/21687 | 13764/22357 |
| assign_spy | – | – | – | – | 0/7024 | 0/8946 | 0/29300 | 0/40969 |
| propose_deal | 0/238 | 0/299 | 0/962 | 0/881 | 0/7963 | 0/6937 | 0/34676 | 0/32575 |
| combine_units | – | – | – | – | 0/6082 | 0/9549 | 0/25209 | 0/37273 |
| research | 13145/13145 | 12667/12667 | 2187/2187 | 2086/2086 | 4117/4117 | 3954/4008 | 16615/16659 | 16325/16325 |
| city_strike | 823/823 | 388/388 | 314/314 | 119/119 | 6516/6517 | 5635/5647 | 28423/28454 | 27257/27338 |
| ranged | 5687/5955 | 8835/9017 | 597/673 | 700/762 | 3691/4109 | 4006/4605 | 16592/18118 | 18299/21888 |
| civic | 12078/12078 | 11812/11812 | 1987/1987 | 1992/1992 | 3374/3374 | 3369/3421 | 13672/13716 | 14155/14155 |
| accept_deal | 0/5089 | 0/2384 | 0/2589 | 0/2115 | 0/5219 | 0/4483 | 0/20185 | 0/17661 |
| spread | 0/1108 | 0/2022 | 0/199 | 0/498 | 0/2821 | 0/5651 | 0/12807 | 0/24184 |
| patronize_great_person | 0/3156 | 0/2849 | 0/625 | 0/570 | 0/3278 | 0/4584 | 0/12421 | 0/18598 |
| condemn_heretic | 0/186 | 0/220 | 0/82 | 0/62 | 0/3170 | 0/2786 | 0/13636 | 0/14445 |
| upgrade_unit | 4755/4948 | 4182/4332 | 587/631 | 487/492 | 1479/1703 | 1352/1665 | 5832/6725 | 5900/7621 |
| recruit_great_person | 0/1244 | 0/7760 | 0/139 | 0/971 | 0/377 | 0/2334 | 0/1591 | 0/10530 |
| attack | 4217/4254 | 5824/5872 | 156/163 | 176/206 | 410/705 | 709/1335 | 1628/3376 | 3244/7029 |
| send_delegation | 0/1539 | 0/1077 | 0/843 | 0/571 | 0/1291 | 0/852 | 0/5008 | 0/3388 |
| denounce | 0/3600 | 0/5067 | 0/85 | 0/285 | 0/271 | 0/878 | 0/558 | 0/3185 |
| promote | 1365/1520 | 2135/2260 | 142/145 | 152/152 | 614/614 | 633/682 | 2463/2478 | 2921/2931 |
| found_city | 2541/2541 | 2589/2590 | 420/420 | 419/420 | 490/500 | 465/467 | 1907/1918 | 1862/1900 |
| spy_mission | – | – | – | – | 0/1738 | 0/6 | 0/6894 | 0/544 |
| reassign_governor | 0/498 | 0/662 | 0/308 | 0/132 | 0/1023 | 0/493 | 0/3444 | 0/1808 |
| trade | 0/235 | 0/55 | 0/494 | 0/109 | 0/807 | 0/184 | 0/2960 | 0/748 |
| unlink_units | 0/178 | 0/362 | 0/20 | 0/46 | 0/261 | 0/339 | 0/928 | 0/1543 |
| send_embassy | – | – | – | – | 0/308 | 0/185 | 0/1137 | 0/776 |
| pillage | 25/25 | 43/45 | 25/37 | 49/49 | 65/67 | 153/155 | 221/229 | 446/461 |
| keep_city | 63/169 | 89/263 | 1/1 | 2/2 | 4/4 | 3/5 | 8/10 | 12/16 |
| declare_war | 19/19 | 44/44 | 13/13 | 24/24 | 14/14 | 20/20 | 61/61 | 81/81 |
| coastal_raid | – | – | – | – | 0/24 | 0/11 | 0/47 | 0/33 |
| encampment_strike | 0/36 | 0/14 | 0/1 | – | – | – | – | 0/5 |
| raze_city | – | 1/1 | – | – | – | – | – | 2/2 |

## Requested production items

These counts include the teacher’s unexecuted orders.

| Item | A full | A fog | B full | B fog | C full | C fog | D full | D fog |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| district:entertainment_complex | 7263 | 7342 | 660 | 804 | 5810 | 6375 | 25298 | 19751 |
| district:campus | 6123 | 6332 | 955 | 1223 | 2782 | 2265 | 11276 | 9875 |
| district:theater_square | 9785 | 9641 | 882 | 837 | 1202 | 1206 | 5342 | 4765 |
| unit:builder | 5170 | 5287 | 781 | 790 | 1296 | 1405 | 5264 | 5822 |
| district:holy_site | 3778 | 3957 | 581 | 685 | 481 | 453 | 2107 | 1929 |
| wonder:mahabodhi_temple | 302 | 360 | 107 | 300 | 1126 | 1754 | 3966 | 5244 |
| district:commercial_hub | 1221 | 1108 | 260 | 212 | 964 | 1135 | 4145 | 3510 |
| building:granary | 2162 | 2497 | 361 | 449 | 443 | 573 | 1672 | 2275 |
| unit:trader | 1474 | 1505 | 266 | 321 | 527 | 760 | 2091 | 2814 |
| project:commercial_hub_investment | 203 | 189 | 51 | 33 | 824 | 705 | 3514 | 4079 |
| unit:settler | 2108 | 2069 | 356 | 360 | 497 | 466 | 1762 | 1865 |
| building:temple | 1887 | 1426 | 750 | 377 | 701 | 360 | 1961 | 1458 |
| project:industrial_zone_logistics | 0 | 2 | 3 | 3 | 583 | 620 | 3140 | 4205 |
| district:harbor | 788 | 551 | 249 | 285 | 675 | 441 | 3171 | 2256 |
| project:campus_research_grants | 214 | 230 | 91 | 35 | 691 | 845 | 2843 | 3436 |
| building:walls | 1560 | 1580 | 282 | 273 | 368 | 424 | 1473 | 1733 |
| repair:district | 824 | 849 | 145 | 176 | 546 | 539 | 1966 | 2115 |
| building:university | 343 | 362 | 91 | 221 | 517 | 628 | 2204 | 2635 |
| unit:slinger | 1690 | 1835 | 285 | 261 | 250 | 274 | 989 | 1102 |
| building:amphitheater | 1445 | 1594 | 144 | 326 | 172 | 404 | 693 | 1797 |
| unit:scout | 1423 | 1607 | 244 | 296 | 221 | 284 | 916 | 1096 |
| building:library | 644 | 474 | 169 | 168 | 296 | 425 | 1284 | 1839 |
| building:shrine | 1343 | 1367 | 206 | 296 | 181 | 221 | 707 | 931 |
| project:theater_square_festival | 960 | 1271 | 166 | 191 | 118 | 275 | 684 | 1155 |
| project:holy_site_prayers | 922 | 985 | 200 | 238 | 182 | 190 | 762 | 798 |
| unit:galley | 900 | 926 | 156 | 152 | 161 | 220 | 677 | 973 |
| district:industrial_zone | 25 | 18 | 15 | 11 | 335 | 170 | 2706 | 750 |
| building:art_museum | 5 | 1 | 2 | 2 | 168 | 502 | 832 | 2278 |
| building:market | 422 | 419 | 80 | 68 | 204 | 308 | 785 | 1411 |
| wonder:great_library | 388 | 482 | 58 | 135 | 135 | 317 | 567 | 1487 |
| building:water_mill | 737 | 958 | 88 | 127 | 95 | 154 | 455 | 789 |
| building:lighthouse | 262 | 161 | 74 | 107 | 188 | 284 | 692 | 1187 |
| project:harbor_shipping | 26 | 9 | 15 | 6 | 266 | 316 | 811 | 1488 |
| building:bank | 7 | 0 | 4 | 0 | 168 | 347 | 664 | 1511 |
| building:medieval_walls | 62 | 44 | 3 | 0 | 184 | 297 | 707 | 1313 |
| unit:skirmisher | 33 | 53 | 16 | 76 | 127 | 304 | 622 | 1288 |
| wonder:kotoku_in | 58 | 39 | 28 | 66 | 469 | 106 | 1004 | 613 |
| district:bath | 291 | 302 | 70 | 56 | 118 | 131 | 577 | 636 |
| building:workshop | 7 | 10 | 2 | 4 | 114 | 202 | 639 | 1097 |
| unit:quadrireme | 201 | 226 | 47 | 51 | 102 | 134 | 483 | 682 |
| unit:spy | 0 | 1 | 0 | 0 | 170 | 175 | 701 | 855 |
| unit:siege_tower | 114 | 124 | 15 | 30 | 85 | 213 | 626 | 686 |
| district:government_plaza | 369 | 412 | 60 | 45 | 75 | 102 | 366 | 428 |
| unit:field_cannon | 0 | 0 | 0 | 0 | 97 | 182 | 568 | 974 |
| unit:pike_and_shot | 0 | 0 | 0 | 0 | 100 | 158 | 660 | 901 |
| building:research_lab | 0 | 0 | 0 | 0 | 148 | 188 | 756 | 705 |
| wonder:oracle | 378 | 409 | 65 | 87 | 71 | 87 | 279 | 402 |
| unit:catapult | 221 | 272 | 32 | 52 | 50 | 127 | 304 | 458 |
| unit:caravel | 1 | 0 | 3 | 3 | 122 | 142 | 517 | 633 |
| building:renaissance_walls | 0 | 0 | 0 | 0 | 120 | 156 | 454 | 675 |
| building:stock_exchange | 0 | 0 | 0 | 0 | 109 | 149 | 396 | 734 |
| building:sewer | 2 | 0 | 0 | 0 | 123 | 146 | 414 | 637 |
| unit:archer | 79 | 130 | 33 | 125 | 34 | 130 | 223 | 559 |
| wonder:hanging_gardens | 324 | 391 | 34 | 52 | 40 | 54 | 162 | 250 |
| unit:spearman | 134 | 175 | 40 | 51 | 58 | 100 | 272 | 397 |
| unit:trebuchet | 0 | 2 | 0 | 1 | 84 | 119 | 458 | 547 |
| unit:crossbowman | 33 | 39 | 0 | 4 | 89 | 125 | 347 | 525 |
| wonder:hagia_sophia | 6 | 0 | 26 | 10 | 30 | 103 | 326 | 604 |
| repair:shrine | 150 | 227 | 30 | 53 | 65 | 66 | 250 | 260 |
| building:ancestral_hall | 250 | 350 | 12 | 14 | 26 | 55 | 99 | 289 |
| building:archaeological_museum | 10 | 4 | 0 | 0 | 56 | 147 | 269 | 571 |
| unit:medic | 1 | 0 | 0 | 0 | 94 | 85 | 410 | 370 |
| repair:workshop | 1 | 0 | 0 | 0 | 67 | 102 | 334 | 419 |
| repair:library | 19 | 8 | 17 | 5 | 98 | 81 | 361 | 323 |
| unit:horseman | 49 | 106 | 21 | 36 | 35 | 92 | 227 | 338 |
| wonder:pyramids | 162 | 173 | 25 | 38 | 30 | 49 | 137 | 186 |
| unit:man_at_arms | 19 | 31 | 9 | 18 | 45 | 87 | 191 | 370 |
| building:foreign_ministry | 190 | 270 | 7 | 7 | 14 | 30 | 59 | 185 |
| unit:legion | 110 | 182 | 26 | 36 | 23 | 66 | 133 | 180 |
| unit:cuirassier | 0 | 0 | 0 | 0 | 69 | 79 | 225 | 382 |
| wonder:university_of_sankore | 0 | 0 | 0 | 0 | 32 | 90 | 59 | 563 |
| unit:battering_ram | 82 | 51 | 54 | 35 | 46 | 42 | 217 | 200 |
| wonder:temple_artemis | 163 | 195 | 17 | 40 | 25 | 36 | 96 | 149 |
| repair:temple | 78 | 109 | 18 | 34 | 37 | 47 | 131 | 202 |
| wonder:great_lighthouse | 39 | 8 | 8 | 32 | 32 | 68 | 112 | 343 |
| unit:bombard | 0 | 0 | 0 | 0 | 57 | 80 | 183 | 307 |
| wonder:apadana | 173 | 193 | 14 | 22 | 11 | 29 | 70 | 105 |
| wonder:etemenanki | 132 | 155 | 14 | 27 | 19 | 27 | 83 | 155 |
| wonder:meenakshi_temple | 24 | 16 | 10 | 16 | 43 | 58 | 130 | 308 |
| unit:heavy_chariot | 48 | 80 | 25 | 18 | 15 | 42 | 135 | 226 |
| building:shipyard | 0 | 0 | 0 | 0 | 31 | 80 | 131 | 339 |
| building:national_history_museum | 156 | 171 | 4 | 5 | 14 | 26 | 59 | 144 |
| repair:amphitheater | 114 | 69 | 9 | 11 | 42 | 46 | 98 | 155 |
| wonder:st_basils_cathedral | 2 | 0 | 0 | 0 | 35 | 65 | 139 | 259 |
| repair:market | 13 | 15 | 7 | 0 | 48 | 54 | 180 | 179 |
| wonder:mausoleum_at_halicarnassus | 14 | 7 | 9 | 12 | 38 | 55 | 137 | 219 |
| repair:lighthouse | 3 | 0 | 1 | 1 | 52 | 30 | 207 | 164 |
| unit:warrior | 123 | 131 | 20 | 24 | 12 | 18 | 45 | 82 |
| wonder:great_bath | 67 | 65 | 7 | 9 | 23 | 33 | 92 | 141 |
| wonder:angkor_wat | 2 | 1 | 1 | 0 | 26 | 37 | 124 | 203 |
| unit:at_crew | 0 | 0 | 0 | 0 | 41 | 28 | 142 | 176 |
| district:diplomatic_quarter | 16 | 10 | 6 | 1 | 31 | 34 | 133 | 150 |
| wonder:machu_picchu | 37 | 38 | 2 | 0 | 27 | 26 | 95 | 141 |
| repair:university | 0 | 0 | 1 | 0 | 46 | 35 | 151 | 112 |
| wonder:mont_st_michel | 0 | 0 | 0 | 0 | 24 | 36 | 94 | 186 |
| wonder:stonehenge | 62 | 60 | 10 | 20 | 12 | 14 | 63 | 96 |
| wonder:kilwa_kisiwani | 46 | 52 | 2 | 2 | 14 | 30 | 57 | 133 |
| wonder:jebel_barkal | 17 | 11 | 7 | 8 | 18 | 33 | 85 | 130 |
| wonder:casa_de_contratacion | 0 | 0 | 0 | 0 | 14 | 36 | 91 | 165 |
| building:seaport | 0 | 0 | 0 | 0 | 17 | 65 | 50 | 174 |
| wonder:chichen_itza | 22 | 25 | 4 | 8 | 14 | 29 | 53 | 149 |
| wonder:colossus | 2 | 1 | 2 | 0 | 24 | 31 | 83 | 160 |
| unit:cavalry | 0 | 0 | 0 | 0 | 7 | 33 | 114 | 146 |
| building:broadcast_center | 0 | 0 | 0 | 0 | 27 | 46 | 107 | 112 |
| unit:ranger | 0 | 0 | 0 | 0 | 4 | 47 | 57 | 156 |
| unit:pikeman | 0 | 0 | 0 | 3 | 10 | 39 | 80 | 127 |
| building:factory | 0 | 0 | 0 | 0 | 20 | 38 | 61 | 130 |
| unit:musketman | 0 | 0 | 0 | 0 | 22 | 32 | 65 | 127 |
| wonder:petra | 4 | 8 | 3 | 12 | 15 | 24 | 61 | 113 |
| wonder:oxford_university | 0 | 0 | 0 | 0 | 29 | 21 | 19 | 160 |
| building:coal_power_plant | 0 | 0 | 0 | 0 | 3 | 39 | 9 | 143 |
| repair:bank | 0 | 0 | 0 | 0 | 28 | 25 | 72 | 63 |
| unit:knight | 0 | 0 | 0 | 0 | 20 | 22 | 58 | 79 |
| wonder:huey_teocalli | 0 | 0 | 0 | 0 | 13 | 24 | 50 | 89 |
| wonder:potala_palace | 0 | 0 | 0 | 0 | 8 | 50 | 40 | 64 |
| wonder:bolshoi_theatre | 0 | 0 | 0 | 0 | 8 | 22 | 31 | 83 |
| unit:privateer | 0 | 0 | 0 | 0 | 7 | 17 | 48 | 66 |
| wonder:taj_mahal | 0 | 0 | 0 | 0 | 12 | 12 | 31 | 83 |
| repair:ancestral_hall | 23 | 21 | 0 | 1 | 6 | 10 | 26 | 45 |
| district:preserve | 61 | 52 | 1 | 0 | 0 | 1 | 3 | 7 |
| project:encampment_training | 50 | 44 | 4 | 0 | 0 | 1 | 3 | 22 |
| wonder:hermitage | 0 | 0 | 0 | 0 | 8 | 9 | 28 | 77 |
| wonder:torre_de_belem | 0 | 0 | 0 | 0 | 4 | 12 | 41 | 63 |
| repair:art_museum | 0 | 0 | 0 | 0 | 19 | 16 | 29 | 54 |
| wonder:orszaghaz | 0 | 0 | 0 | 0 | 8 | 5 | 33 | 63 |
| district:encampment | 44 | 39 | 5 | 1 | 2 | 3 | 5 | 7 |
| building:grove | 41 | 40 | 0 | 0 | 0 | 0 | 1 | 4 |
| district:dam | 0 | 0 | 0 | 0 | 6 | 9 | 34 | 35 |
| building:barracks | 33 | 36 | 2 | 0 | 1 | 0 | 2 | 7 |
| wonder:cristo_redentor | 0 | 0 | 0 | 0 | 5 | 7 | 12 | 53 |
| district:neighborhood | 0 | 0 | 0 | 0 | 5 | 6 | 19 | 47 |
| wonder:forbidden_city | 0 | 0 | 0 | 0 | 3 | 4 | 22 | 46 |
| wonder:broadway | 0 | 0 | 0 | 0 | 2 | 14 | 9 | 48 |
| unit:courser | 0 | 0 | 0 | 0 | 8 | 9 | 18 | 38 |
| unit:frigate | 0 | 0 | 0 | 0 | 6 | 2 | 21 | 43 |
| unit:supply_convoy | 0 | 0 | 0 | 0 | 6 | 5 | 33 | 25 |
| repair:foreign_ministry | 13 | 10 | 0 | 0 | 5 | 1 | 11 | 26 |
| wonder:statue_of_liberty | 0 | 0 | 0 | 0 | 4 | 1 | 25 | 36 |
| repair:stock_exchange | 0 | 0 | 0 | 0 | 8 | 7 | 24 | 16 |
| wonder:panama_canal | 0 | 0 | 0 | 0 | 5 | 10 | 5 | 35 |
| repair:archaeological_museum | 0 | 0 | 0 | 0 | 6 | 4 | 19 | 23 |
| repair:shipyard | 0 | 0 | 0 | 0 | 9 | 3 | 16 | 20 |
| building:consulate | 3 | 3 | 1 | 0 | 3 | 5 | 16 | 16 |
| wonder:big_ben | 0 | 0 | 0 | 0 | 6 | 1 | 12 | 27 |
| repair:national_history_museum | 3 | 6 | 0 | 0 | 4 | 1 | 10 | 19 |
| wonder:eiffel_tower | 0 | 0 | 0 | 0 | 1 | 5 | 16 | 21 |
| unit:observation_balloon | 0 | 0 | 0 | 0 | 5 | 4 | 9 | 22 |
| unit:line_infantry | 0 | 0 | 0 | 0 | 0 | 1 | 12 | 24 |
| unit:artillery | 0 | 0 | 0 | 0 | 8 | 2 | 8 | 18 |
| project:convert_reactor_to_coal | 0 | 0 | 0 | 0 | 4 | 8 | 0 | 22 |
| building:arena | 6 | 4 | 0 | 2 | 1 | 9 | 3 | 7 |
| project:bread_and_circuses | 0 | 0 | 0 | 0 | 0 | 23 | 3 | 3 |
| unit:machine_gun | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 6 |
| building:oil_power_plant | 0 | 0 | 0 | 0 | 14 | 0 | 4 | 9 |
| repair:factory | 0 | 0 | 0 | 0 | 1 | 2 | 4 | 15 |
| unit:tank | 0 | 0 | 0 | 0 | 6 | 2 | 3 | 11 |
| wonder:venetian_arsenal | 0 | 0 | 0 | 0 | 0 | 4 | 10 | 8 |
| project:repair_outer_defenses | 8 | 0 | 0 | 0 | 1 | 0 | 5 | 7 |
| building:armory | 10 | 7 | 0 | 0 | 0 | 0 | 1 | 1 |
| building:shopping_mall | 0 | 0 | 0 | 0 | 0 | 2 | 5 | 11 |
| unit:ironclad | 0 | 0 | 0 | 0 | 5 | 4 | 2 | 5 |
| repair:research_lab | 0 | 0 | 0 | 0 | 1 | 3 | 9 | 3 |
| wonder:ruhr_valley | 0 | 0 | 0 | 0 | 1 | 0 | 13 | 1 |
| building:chancery | 0 | 0 | 0 | 0 | 1 | 1 | 7 | 6 |
| project:manhattan_project | 0 | 0 | 0 | 0 | 0 | 0 | 6 | 7 |
| project:convert_reactor_to_oil | 0 | 0 | 0 | 0 | 0 | 6 | 0 | 6 |
| repair:barracks | 4 | 4 | 1 | 0 | 0 | 0 | 0 | 0 |
| building:grand_masters_chapel | 2 | 2 | 0 | 1 | 0 | 1 | 1 | 2 |
| building:zoo | 0 | 0 | 0 | 0 | 2 | 2 | 2 | 3 |
| wonder:great_zimbabwe | 0 | 0 | 0 | 0 | 0 | 1 | 4 | 4 |
| repair:grove | 3 | 4 | 0 | 0 | 0 | 0 | 0 | 0 |
| wonder:golden_gate_bridge | 0 | 0 | 0 | 0 | 1 | 1 | 2 | 3 |
| unit:modern_at | 0 | 0 | 0 | 0 | 0 | 0 | 5 | 2 |
| wonder:colosseum | 1 | 0 | 0 | 2 | 0 | 1 | 1 | 1 |
| building:food_market | 0 | 0 | 0 | 0 | 1 | 3 | 0 | 2 |
| project:repair_encampment | 1 | 0 | 0 | 0 | 0 | 1 | 0 | 3 |
| building:flood_barrier | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 4 |
| building:military_academy | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 5 |
| wonder:statue_of_zeus | 2 | 1 | 1 | 0 | 0 | 0 | 0 | 0 |
| unit:spec_ops | 0 | 0 | 0 | 0 | 1 | 1 | 1 | 1 |
| repair:broadcast_center | 0 | 0 | 0 | 0 | 0 | 1 | 3 | 0 |
| repair:shopping_mall | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 4 |
| repair:arena | 1 | 0 | 0 | 0 | 2 | 0 | 0 | 0 |
| repair:coal_power_plant | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 2 |
| repair:oil_power_plant | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 3 |
| formation:heavy_chariot:1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 3 |
| repair:grand_masters_chapel | 1 | 0 | 0 | 0 | 0 | 1 | 0 | 0 |
| repair:seaport | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 1 |
| unit:drone | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 |
| repair:consulate | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 |
| wonder:alhambra | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 |
| wonder:terracotta_army | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| unit:battleship | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0 |
| building:sanctuary | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| building:hydroelectric_dam | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| repair:chancery | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| unit:destroyer | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| formation:cavalry:1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |

## Secondary win diagnostics

These calculations treat pairs as independent and ignore map clustering. The gate uses the map-clustered 95% intervals computed by [ttm_stats.py](../scripts/ttm_stats.py).

| Study | Menu only | Native only | McNemar p | Tango 95% CI (pp) |
| --- | ---: | ---: | ---: | ---: |
| A full | 31 | 256 | 3.238e-45 | [-42.097, -32.790] |
| A fog | 29 | 222 | 5.199e-38 | [-36.643, -27.654] |
| B full | 0 | 0 | 1 | [-3.699, 3.699] |
| B fog | 0 | 2 | 0.5 | [-7.001, 1.773] |
| C full | 0 | 12 | 0.0004883 | [-19.812, -6.999] |
| C fog | 0 | 17 | 1.526e-05 | [-25.548, -10.894] |
| D full | 0 | 29 | 3.725e-09 | [-10.218, -5.095] |
| D fog | 2 | 49 | 1.179e-12 | [-15.389, -8.730] |
