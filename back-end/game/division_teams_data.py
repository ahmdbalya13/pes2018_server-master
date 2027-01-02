"""
Complete PES 2018 Online Divisions & Team Play team list (432 active non-fake clubs & National Teams).
Generated from dt80_1305E_ps3.cpk (Team.bin), dt10_ps3.dat (Team4.bin), and LIVE00000000 (v20270105).
Fits safely inside /EBOOT.ELF CMD_GET_GAME_TEAM_LIST buffer (0x320 = 800 entries @ 0x0153c308).
"""

from typing import Any, Dict, List

DEFAULT_DIVISION_TEAMS: List[Dict[str, Any]] = [
    {'team_id': 1, 'team_class': 'B', 'division_point': 430},  # IRELAND
    {'team_id': 2, 'team_class': 'B', 'division_point': 430},  # NORTHERN IRELAND
    {'team_id': 3, 'team_class': 'B', 'division_point': 420},  # SCOTLAND
    {'team_id': 4, 'team_class': 'D', 'division_point': 600},  # WALES
    {'team_id': 5, 'team_class': 'A', 'division_point': 320},  # ENGLAND
    {'team_id': 6, 'team_class': 'B', 'division_point': 440},  # PORTUGAL
    {'team_id': 7, 'team_class': 'A', 'division_point': 310},  # SPAIN
    {'team_id': 8, 'team_class': 'A', 'division_point': 310},  # FRANCE
    {'team_id': 9, 'team_class': 'C', 'division_point': 570},  # BELGIUM
    {'team_id': 10, 'team_class': 'D', 'division_point': 680},  # NETHERLANDS
    {'team_id': 11, 'team_class': 'C', 'division_point': 550},  # SWITZERLAND
    {'team_id': 12, 'team_class': 'C', 'division_point': 560},  # ITALY
    {'team_id': 13, 'team_class': 'B', 'division_point': 440},  # CZECH REPUBLIC
    {'team_id': 14, 'team_class': 'A', 'division_point': 320},  # GERMANY
    {'team_id': 15, 'team_class': 'D', 'division_point': 670},  # DENMARK
    {'team_id': 16, 'team_class': 'C', 'division_point': 530},  # NORWAY
    {'team_id': 17, 'team_class': 'C', 'division_point': 550},  # SWEDEN
    {'team_id': 19, 'team_class': 'B', 'division_point': 370},  # POLAND
    {'team_id': 20, 'team_class': 'B', 'division_point': 410},  # SLOVAKIA
    {'team_id': 21, 'team_class': 'B', 'division_point': 410},  # AUSTRIA
    {'team_id': 22, 'team_class': 'C', 'division_point': 550},  # HUNGARY
    {'team_id': 23, 'team_class': 'B', 'division_point': 420},  # SLOVENIA
    {'team_id': 24, 'team_class': 'D', 'division_point': 590},  # CROATIA
    {'team_id': 26, 'team_class': 'B', 'division_point': 440},  # ROMANIA
    {'team_id': 27, 'team_class': 'B', 'division_point': 440},  # BULGARIA
    {'team_id': 28, 'team_class': 'D', 'division_point': 620},  # GREECE
    {'team_id': 29, 'team_class': 'C', 'division_point': 490},  # TURKEY
    {'team_id': 30, 'team_class': 'C', 'division_point': 480},  # UKRAINE
    {'team_id': 31, 'team_class': 'C', 'division_point': 550},  # RUSSIA
    {'team_id': 32, 'team_class': 'C', 'division_point': 540},  # MOROCCO
    {'team_id': 33, 'team_class': 'C', 'division_point': 520},  # TUNISIA
    {'team_id': 34, 'team_class': 'C', 'division_point': 540},  # EGYPT
    {'team_id': 35, 'team_class': 'C', 'division_point': 490},  # NIGERIA
    {'team_id': 36, 'team_class': 'C', 'division_point': 490},  # CAMEROON
    {'team_id': 37, 'team_class': 'C', 'division_point': 490},  # SOUTH AFRICA
    {'team_id': 38, 'team_class': 'B', 'division_point': 440},  # SENEGAL
    {'team_id': 39, 'team_class': 'B', 'division_point': 440},  # USA
    {'team_id': 40, 'team_class': 'C', 'division_point': 560},  # MEXICO
    {'team_id': 41, 'team_class': 'A', 'division_point': 350},  # JAMAICA
    {'team_id': 42, 'team_class': 'C', 'division_point': 490},  # COSTA RICA
    {'team_id': 43, 'team_class': 'C', 'division_point': 470},  # HONDURAS
    {'team_id': 44, 'team_class': 'C', 'division_point': 560},  # COLOMBIA
    {'team_id': 45, 'team_class': 'A', 'division_point': 310},  # BRAZIL
    {'team_id': 46, 'team_class': 'D', 'division_point': 610},  # PERU
    {'team_id': 47, 'team_class': 'D', 'division_point': 630},  # CHILE
    {'team_id': 48, 'team_class': 'C', 'division_point': 520},  # PARAGUAY
    {'team_id': 49, 'team_class': 'D', 'division_point': 640},  # URUGUAY
    {'team_id': 50, 'team_class': 'A', 'division_point': 310},  # ARGENTINA
    {'team_id': 51, 'team_class': 'B', 'division_point': 410},  # ECUADOR
    {'team_id': 52, 'team_class': 'C', 'division_point': 520},  # JAPAN
    {'team_id': 53, 'team_class': 'C', 'division_point': 500},  # REPUBLIC OF KOREA
    {'team_id': 54, 'team_class': 'A', 'division_point': 330},  # CHINA
    {'team_id': 55, 'team_class': 'C', 'division_point': 570},  # IRAN
    {'team_id': 56, 'team_class': 'B', 'division_point': 430},  # SAUDI ARABIA
    {'team_id': 57, 'team_class': 'C', 'division_point': 550},  # AUSTRALIA
    {'team_id': 100, 'team_class': 'C', 'division_point': 540},  # MANCHESTER UNITED
    {'team_id': 101, 'team_class': 'A', 'division_point': 320},  # ARSENAL FC
    {'team_id': 102, 'team_class': 'B', 'division_point': 410},  # CHELSEA FC
    {'team_id': 103, 'team_class': 'A', 'division_point': 320},  # LIVERPOOL FC
    {'team_id': 104, 'team_class': 'C', 'division_point': 460},  # LEEDS UNITED
    {'team_id': 105, 'team_class': 'A', 'division_point': 350},  # WEST HAM UNITED
    {'team_id': 106, 'team_class': 'B', 'division_point': 450},  # NEWCASTLE UNITED
    {'team_id': 107, 'team_class': 'C', 'division_point': 570},  # ASTON VILLA
    {'team_id': 108, 'team_class': 'A', 'division_point': 300},  # FC BARCELONA
    {'team_id': 109, 'team_class': 'A', 'division_point': 300},  # REAL MADRID
    {'team_id': 110, 'team_class': 'B', 'division_point': 390},  # VALENCIA CLUB DE FÚTBOL
    {'team_id': 111, 'team_class': 'B', 'division_point': 430},  # DEPORTIVO LA CORUÑA
    {'team_id': 112, 'team_class': 'C', 'division_point': 490},  # AS MONACO
    {'team_id': 113, 'team_class': 'A', 'division_point': 320},  # OLYMPIQUE DE MARSEILLE
    {'team_id': 114, 'team_class': 'A', 'division_point': 310},  # PARIS SAINT-GERMAIN
    {'team_id': 115, 'team_class': 'D', 'division_point': 640},  # GIRONDINS DE BORDEAUX
    {'team_id': 116, 'team_class': 'C', 'division_point': 460},  # AFC AJAX
    {'team_id': 117, 'team_class': 'B', 'division_point': 370},  # FEYENOORD ROTTERDAM
    {'team_id': 118, 'team_class': 'B', 'division_point': 400},  # PSV EINDHOVEN
    {'team_id': 119, 'team_class': 'B', 'division_point': 430},  # INTER
    {'team_id': 120, 'team_class': 'A', 'division_point': 330},  # JUVENTUS FC
    {'team_id': 121, 'team_class': 'C', 'division_point': 500},  # AC MILAN
    {'team_id': 122, 'team_class': 'C', 'division_point': 490},  # S.S. LAZIO
    {'team_id': 123, 'team_class': 'B', 'division_point': 360},  # PARMA CALCIO
    {'team_id': 124, 'team_class': 'A', 'division_point': 340},  # ACF FIORENTINA
    {'team_id': 125, 'team_class': 'C', 'division_point': 470},  # AS ROMA
    {'team_id': 126, 'team_class': 'B', 'division_point': 390},  # BORUSSIA DORTMUND
    {'team_id': 130, 'team_class': 'B', 'division_point': 440},  # GALATASARAY SK
    {'team_id': 133, 'team_class': 'E', 'division_point': 730},  # OLYMPIAKOS PIRAEUS
    {'team_id': 134, 'team_class': 'D', 'division_point': 690},  # FC DYNAMO KYIV
    {'team_id': 135, 'team_class': 'D', 'division_point': 610},  # FK SPARTAK MOSKVA
    {'team_id': 136, 'team_class': 'A', 'division_point': 350},  # CR VASCO DA GAMA
    {'team_id': 137, 'team_class': 'D', 'division_point': 630},  # PALMEIRAS
    {'team_id': 138, 'team_class': 'A', 'division_point': 350},  # CA RIVER PLATE
    {'team_id': 139, 'team_class': 'B', 'division_point': 420},  # CA BOCA JUNIORS
    {'team_id': 146, 'team_class': 'D', 'division_point': 660},  # KASHIMA ANTLERS
    {'team_id': 147, 'team_class': 'D', 'division_point': 660},  # URAWA RED DIAMONDS
    {'team_id': 157, 'team_class': 'D', 'division_point': 660},  # GAMBA OSAKA
    {'team_id': 163, 'team_class': 'D', 'division_point': 660},  # KAWASAKI FRONTALE
    {'team_id': 172, 'team_class': 'B', 'division_point': 400},  # ATLÉTICO DE MADRID
    {'team_id': 173, 'team_class': 'A', 'division_point': 310},  # MANCHESTER CITY
    {'team_id': 174, 'team_class': 'A', 'division_point': 340},  # RSC ANDERLECHT
    {'team_id': 177, 'team_class': 'C', 'division_point': 470},  # EVERTON FC
    {'team_id': 178, 'team_class': 'C', 'division_point': 530},  # FULHAM FC
    {'team_id': 179, 'team_class': 'A', 'division_point': 320},  # TOTTENHAM HOTSPUR
    {'team_id': 180, 'team_class': 'B', 'division_point': 430},  # AJ AUXERRE
    {'team_id': 181, 'team_class': 'C', 'division_point': 540},  # OLYMPIQUE LYONNAIS
    {'team_id': 182, 'team_class': 'C', 'division_point': 490},  # RC LENS
    {'team_id': 184, 'team_class': 'E', 'division_point': 750},  # FC SCHALKE 04
    {'team_id': 186, 'team_class': 'C', 'division_point': 460},  # BOLOGNA FC 1909
    {'team_id': 187, 'team_class': 'D', 'division_point': 670},  # BRESCIA CALCIO
    {'team_id': 188, 'team_class': 'C', 'division_point': 520},  # COMO 1907
    {'team_id': 190, 'team_class': 'A', 'division_point': 330},  # UDINESE CALCIO
    {'team_id': 191, 'team_class': 'B', 'division_point': 420},  # SL BENFICA
    {'team_id': 192, 'team_class': 'B', 'division_point': 390},  # FC PORTO
    {'team_id': 193, 'team_class': 'A', 'division_point': 320},  # SPORTING CP
    {'team_id': 194, 'team_class': 'C', 'division_point': 490},  # REAL BETIS
    {'team_id': 195, 'team_class': 'A', 'division_point': 320},  # CELTA VIGO
    {'team_id': 196, 'team_class': 'C', 'division_point': 490},  # REAL SOCIEDAD
    {'team_id': 197, 'team_class': 'C', 'division_point': 530},  # FENERBAHÇE SK
    {'team_id': 198, 'team_class': 'D', 'division_point': 700},  # PANATHINAIKOS FC
    {'team_id': 201, 'team_class': 'D', 'division_point': 600},  # BIRMINGHAM CITY
    {'team_id': 202, 'team_class': 'D', 'division_point': 600},  # BOLTON WANDERERS
    {'team_id': 204, 'team_class': 'C', 'division_point': 470},  # LEICESTER CITY
    {'team_id': 205, 'team_class': 'B', 'division_point': 430},  # MIDDLESBROUGH
    {'team_id': 207, 'team_class': 'A', 'division_point': 340},  # SOUTHAMPTON FC
    {'team_id': 208, 'team_class': 'B', 'division_point': 450},  # WOLVERHAMPTON
    {'team_id': 209, 'team_class': 'D', 'division_point': 650},  # AC AJACCIO
    {'team_id': 210, 'team_class': 'A', 'division_point': 320},  # SC BASTIA
    {'team_id': 211, 'team_class': 'B', 'division_point': 420},  # EN AVANT DE GUINGAMP
    {'team_id': 213, 'team_class': 'B', 'division_point': 450},  # LOSC LILLE
    {'team_id': 215, 'team_class': 'C', 'division_point': 530},  # MONTPELLIER HÉRAULT SC
    {'team_id': 216, 'team_class': 'C', 'division_point': 480},  # FC NANTES
    {'team_id': 217, 'team_class': 'A', 'division_point': 350},  # OGC NICE
    {'team_id': 218, 'team_class': 'B', 'division_point': 390},  # STADE RENNAIS FC
    {'team_id': 219, 'team_class': 'D', 'division_point': 590},  # FC SOCHAUX MONTBÉLIARD
    {'team_id': 221, 'team_class': 'A', 'division_point': 340},  # TOULOUSE FC
    {'team_id': 234, 'team_class': 'B', 'division_point': 410},  # ATALANTA B.C.
    {'team_id': 235, 'team_class': 'A', 'division_point': 300},  # EMPOLI FC
    {'team_id': 238, 'team_class': 'B', 'division_point': 430},  # PALERMO FC
    {'team_id': 240, 'team_class': 'A', 'division_point': 340},  # U.C. SAMPDORIA
    {'team_id': 242, 'team_class': 'B', 'division_point': 420},  # AZ ALKMAAR
    {'team_id': 243, 'team_class': 'D', 'division_point': 600},  # ADO DEN HAAG
    {'team_id': 244, 'team_class': 'A', 'division_point': 310},  # FC GRONINGEN
    {'team_id': 245, 'team_class': 'B', 'division_point': 370},  # SC HEERENVEEN
    {'team_id': 246, 'team_class': 'C', 'division_point': 470},  # NAC BREDA
    {'team_id': 248, 'team_class': 'C', 'division_point': 570},  # RODA JC KERKRADE
    {'team_id': 250, 'team_class': 'B', 'division_point': 390},  # FC TWENTE
    {'team_id': 251, 'team_class': 'B', 'division_point': 440},  # FC UTRECHT
    {'team_id': 252, 'team_class': 'D', 'division_point': 680},  # VITESSE
    {'team_id': 255, 'team_class': 'D', 'division_point': 640},  # WILLEM II
    {'team_id': 256, 'team_class': 'B', 'division_point': 420},  # PEC ZWOLLE
    {'team_id': 258, 'team_class': 'A', 'division_point': 350},  # ATHLETIC CLUB
    {'team_id': 259, 'team_class': 'D', 'division_point': 620},  # RCD ESPANYOL
    {'team_id': 260, 'team_class': 'B', 'division_point': 390},  # MÁLAGA CF
    {'team_id': 263, 'team_class': 'B', 'division_point': 450},  # CA OSASUNA
    {'team_id': 265, 'team_class': 'B', 'division_point': 400},  # SEVILLA FC
    {'team_id': 266, 'team_class': 'B', 'division_point': 420},  # REAL VALLADOLID
    {'team_id': 267, 'team_class': 'A', 'division_point': 350},  # VILLARREAL CF
    {'team_id': 268, 'team_class': 'B', 'division_point': 410},  # REAL ZARAGOZA
    {'team_id': 269, 'team_class': 'B', 'division_point': 380},  # CLUB BRUGGE
    {'team_id': 270, 'team_class': 'E', 'division_point': 740},  # AEK ATHENS FC
    {'team_id': 273, 'team_class': 'C', 'division_point': 470},  # BEŞİKTAŞ JK
    {'team_id': 274, 'team_class': 'A', 'division_point': 330},  # CRUZEIRO EC
    {'team_id': 277, 'team_class': 'D', 'division_point': 660},  # SUWON BLUEWINGS
    {'team_id': 282, 'team_class': 'D', 'division_point': 660},  # FC SEOUL
    {'team_id': 306, 'team_class': 'D', 'division_point': 660},  # JIANGSU SUNING FC
    {'team_id': 310, 'team_class': 'D', 'division_point': 660},  # GUANGZHOU EVERGRANDE
    {'team_id': 317, 'team_class': 'D', 'division_point': 640},  # ASCOLI CALCIO
    {'team_id': 319, 'team_class': 'A', 'division_point': 350},  # FC BARI
    {'team_id': 320, 'team_class': 'B', 'division_point': 400},  # CAGLIARI CALCIO
    {'team_id': 323, 'team_class': 'B', 'division_point': 390},  # GENOA CFC
    {'team_id': 327, 'team_class': 'B', 'division_point': 440},  # SSC NAPOLI
    {'team_id': 328, 'team_class': 'A', 'division_point': 340},  # PESCARA CALCIO
    {'team_id': 331, 'team_class': 'D', 'division_point': 600},  # TERNANA CALCIO
    {'team_id': 333, 'team_class': 'B', 'division_point': 390},  # TORINO FOOTBALL CLUB
    {'team_id': 336, 'team_class': 'A', 'division_point': 340},  # HELLAS VERONA FC
    {'team_id': 344, 'team_class': 'B', 'division_point': 420},  # SBV EXCELSIOR
    {'team_id': 349, 'team_class': 'B', 'division_point': 390},  # HERACLES ALMELO
    {'team_id': 351, 'team_class': 'B', 'division_point': 410},  # SPARTA ROTTERDAM
    {'team_id': 355, 'team_class': 'D', 'division_point': 590},  # VVV VENLO
    {'team_id': 357, 'team_class': 'B', 'division_point': 420},  # UD ALMERÍA
    {'team_id': 359, 'team_class': 'B', 'division_point': 430},  # CÓRDOBA CF
    {'team_id': 362, 'team_class': 'B', 'division_point': 420},  # GETAFE CF
    {'team_id': 363, 'team_class': 'B', 'division_point': 390},  # SPORTING GIJÓN
    {'team_id': 364, 'team_class': 'A', 'division_point': 330},  # UD LAS PALMAS
    {'team_id': 366, 'team_class': 'A', 'division_point': 330},  # LEVANTE UD
    {'team_id': 368, 'team_class': 'B', 'division_point': 390},  # ELCHE CF
    {'team_id': 370, 'team_class': 'C', 'division_point': 490},  # RAYO VALLECANO
    {'team_id': 377, 'team_class': 'C', 'division_point': 470},  # BRIGHTON & HOVE ALBION
    {'team_id': 378, 'team_class': 'B', 'division_point': 410},  # BURNLEY FC
    {'team_id': 379, 'team_class': 'D', 'division_point': 610},  # CARDIFF CITY
    {'team_id': 382, 'team_class': 'B', 'division_point': 370},  # CRYSTAL PALACE
    {'team_id': 383, 'team_class': 'B', 'division_point': 400},  # DERBY COUNTY
    {'team_id': 386, 'team_class': 'B', 'division_point': 430},  # IPSWICH TOWN
    {'team_id': 387, 'team_class': 'B', 'division_point': 370},  # MILLWALL FC
    {'team_id': 388, 'team_class': 'B', 'division_point': 370},  # NORWICH CITY
    {'team_id': 389, 'team_class': 'A', 'division_point': 330},  # NOTTINGHAM FOREST
    {'team_id': 391, 'team_class': 'C', 'division_point': 570},  # READING FC
    {'team_id': 394, 'team_class': 'B', 'division_point': 400},  # SHEFFIELD WEDNESDAY
    {'team_id': 395, 'team_class': 'B', 'division_point': 430},  # STOKE CITY
    {'team_id': 396, 'team_class': 'A', 'division_point': 340},  # SUNDERLAND AFC
    {'team_id': 398, 'team_class': 'A', 'division_point': 350},  # WATFORD FC
    {'team_id': 399, 'team_class': 'C', 'division_point': 540},  # WEST BROMWICH ALBION
    {'team_id': 403, 'team_class': 'C', 'division_point': 530},  # ANGERS SCO
    {'team_id': 405, 'team_class': 'D', 'division_point': 630},  # STADE MALHERBE CAEN
    {'team_id': 406, 'team_class': 'C', 'division_point': 560},  # CHÂTEAUROUX
    {'team_id': 407, 'team_class': 'D', 'division_point': 610},  # CLERMONT FOOT
    {'team_id': 413, 'team_class': 'B', 'division_point': 390},  # HAVRE AC
    {'team_id': 414, 'team_class': 'A', 'division_point': 350},  # FC LORIENT
    {'team_id': 415, 'team_class': 'C', 'division_point': 480},  # AS NANCY LORRAINE
    {'team_id': 416, 'team_class': 'D', 'division_point': 610},  # CHAMOIS NIORTAIS FC
    {'team_id': 418, 'team_class': 'A', 'division_point': 340},  # AS SAINT-ÉTIENNE
    {'team_id': 420, 'team_class': 'B', 'division_point': 400},  # ESTAC TROYES
    {'team_id': 1010, 'team_class': 'C', 'division_point': 470},  # IRAQ
    {'team_id': 1011, 'team_class': 'B', 'division_point': 430},  # JORDAN
    {'team_id': 1012, 'team_class': 'C', 'division_point': 510},  # KOREA DPR
    {'team_id': 1013, 'team_class': 'C', 'division_point': 580},  # INDONESIA
    {'team_id': 1015, 'team_class': 'C', 'division_point': 530},  # LEBANON
    {'team_id': 1022, 'team_class': 'B', 'division_point': 430},  # OMAN
    {'team_id': 1026, 'team_class': 'C', 'division_point': 470},  # QATAR
    {'team_id': 1031, 'team_class': 'C', 'division_point': 490},  # THAILAND
    {'team_id': 1032, 'team_class': 'C', 'division_point': 540},  # UNITED ARAB EMIRATES
    {'team_id': 1040, 'team_class': 'B', 'division_point': 430},  # ALGERIA
    {'team_id': 1044, 'team_class': 'B', 'division_point': 450},  # BURKINA FASO
    {'team_id': 1051, 'team_class': 'B', 'division_point': 420},  # CÔTE D'IVOIRE
    {'team_id': 1058, 'team_class': 'B', 'division_point': 420},  # GHANA
    {'team_id': 1059, 'team_class': 'C', 'division_point': 480},  # GUINEA
    {'team_id': 1067, 'team_class': 'C', 'division_point': 540},  # MALI
    {'team_id': 1083, 'team_class': 'B', 'division_point': 430},  # ZAMBIA
    {'team_id': 1113, 'team_class': 'A', 'division_point': 350},  # PANAMA
    {'team_id': 1128, 'team_class': 'C', 'division_point': 500},  # BOLIVIA
    {'team_id': 1129, 'team_class': 'C', 'division_point': 470},  # VENEZUELA
    {'team_id': 1141, 'team_class': 'C', 'division_point': 580},  # NEW ZEALAND
    {'team_id': 1164, 'team_class': 'C', 'division_point': 490},  # ISRAEL
    {'team_id': 1165, 'team_class': 'B', 'division_point': 430},  # ALBANIA
    {'team_id': 1170, 'team_class': 'E', 'division_point': 760},  # BOSNIA AND HERZEGOVINA
    {'team_id': 1175, 'team_class': 'D', 'division_point': 610},  # ICELAND
    {'team_id': 1184, 'team_class': 'B', 'division_point': 430},  # UZBEKISTAN
    {'team_id': 1196, 'team_class': 'A', 'division_point': 340},  # KAA GENT
    {'team_id': 1203, 'team_class': 'D', 'division_point': 660},  # GNK DINAMO ZAGREB
    {'team_id': 1207, 'team_class': 'C', 'division_point': 490},  # FC KØBENHAVN
    {'team_id': 1212, 'team_class': 'D', 'division_point': 650},  # PAOK THESSALONIKI FC
    {'team_id': 1216, 'team_class': 'D', 'division_point': 630},  # FC STEAUA BUCUREŞTI SA
    {'team_id': 1217, 'team_class': 'D', 'division_point': 660},  # PFK CSKA MOSKVA
    {'team_id': 1218, 'team_class': 'D', 'division_point': 690},  # FK ZENIT ST. PETERSBURG
    {'team_id': 1232, 'team_class': 'D', 'division_point': 650},  # FC SHAKHTAR DONETSK
    {'team_id': 1236, 'team_class': 'A', 'division_point': 340},  # ARGENTINOS JUNIORS
    {'team_id': 1237, 'team_class': 'A', 'division_point': 310},  # RACING CLUB
    {'team_id': 1238, 'team_class': 'B', 'division_point': 410},  # ESTUDIANTES DE LA PLATA
    {'team_id': 1239, 'team_class': 'B', 'division_point': 360},  # GIMNASIA LA PLATA
    {'team_id': 1240, 'team_class': 'B', 'division_point': 390},  # CA INDEPENDIENTE
    {'team_id': 1241, 'team_class': 'B', 'division_point': 450},  # NEWELL'S OLD BOYS
    {'team_id': 1242, 'team_class': 'A', 'division_point': 340},  # CA ROSARIO CENTRAL
    {'team_id': 1243, 'team_class': 'A', 'division_point': 340},  # SAN LORENZO
    {'team_id': 1244, 'team_class': 'D', 'division_point': 600},  # VÉLEZ SARSFIELD
    {'team_id': 1245, 'team_class': 'D', 'division_point': 610},  # ATLÉTICO MINEIRO
    {'team_id': 1246, 'team_class': 'D', 'division_point': 610},  # BOTAFOGO
    {'team_id': 1247, 'team_class': 'C', 'division_point': 470},  # SC CORINTHIANS PAULISTA
    {'team_id': 1248, 'team_class': 'C', 'division_point': 490},  # C.R. FLAMENGO
    {'team_id': 1249, 'team_class': 'B', 'division_point': 430},  # FLUMINENSE FC
    {'team_id': 1250, 'team_class': 'B', 'division_point': 370},  # GRÊMIO
    {'team_id': 1252, 'team_class': 'B', 'division_point': 440},  # SC INTERNACIONAL
    {'team_id': 1254, 'team_class': 'C', 'division_point': 520},  # SANTOS F.C.
    {'team_id': 1255, 'team_class': 'B', 'division_point': 440},  # SÃO PAULO FC
    {'team_id': 1256, 'team_class': 'B', 'division_point': 410},  # COLO COLO
    {'team_id': 1258, 'team_class': 'A', 'division_point': 340},  # MILLONARIOS
    {'team_id': 1327, 'team_class': 'A', 'division_point': 340},  # QUEENS PARK RANGERS
    {'team_id': 1328, 'team_class': 'D', 'division_point': 660},  # DIJON FCO
    {'team_id': 1329, 'team_class': 'D', 'division_point': 590},  # STADE BRESTOIS 29
    {'team_id': 1330, 'team_class': 'C', 'division_point': 500},  # STADE DE REIMS
    {'team_id': 1335, 'team_class': 'D', 'division_point': 660},  # AL AIN SCC
    {'team_id': 1346, 'team_class': 'D', 'division_point': 660},  # AL RAYYAN SC
    {'team_id': 1349, 'team_class': 'D', 'division_point': 660},  # AL AHLI SC (JEDDAH)
    {'team_id': 1362, 'team_class': 'B', 'division_point': 430},  # CESENA
    {'team_id': 1363, 'team_class': 'D', 'division_point': 620},  # FC CROTONE
    {'team_id': 1489, 'team_class': 'D', 'division_point': 660},  # AL HILAL FC (RIYADH)
    {'team_id': 1528, 'team_class': 'D', 'division_point': 640},  # VALENCIENNES FC
    {'team_id': 1550, 'team_class': 'B', 'division_point': 380},  # SERBIA
    {'team_id': 1576, 'team_class': 'D', 'division_point': 660},  # ESTEGHLAL FC
    {'team_id': 1588, 'team_class': 'D', 'division_point': 620},  # BARNSLEY
    {'team_id': 1589, 'team_class': 'A', 'division_point': 340},  # HULL CITY
    {'team_id': 1600, 'team_class': 'A', 'division_point': 330},  # SPEZIA
    {'team_id': 1602, 'team_class': 'D', 'division_point': 650},  # TOURS FC
    {'team_id': 1702, 'team_class': 'E', 'division_point': 750},  # MALMÖ FF
    {'team_id': 1706, 'team_class': 'A', 'division_point': 350},  # FC BASEL 1893
    {'team_id': 1741, 'team_class': 'D', 'division_point': 660},  # FK BUNYODKOR
    {'team_id': 1760, 'team_class': 'C', 'division_point': 530},  # BRISTOL CITY
    {'team_id': 1765, 'team_class': 'B', 'division_point': 380},  # GRANADA
    {'team_id': 1804, 'team_class': 'B', 'division_point': 440},  # VITORIA SC
    {'team_id': 1904, 'team_class': 'D', 'division_point': 660},  # AL JAZIRA SCC
    {'team_id': 1909, 'team_class': 'B', 'division_point': 370},  # SWANSEA CITY
    {'team_id': 1910, 'team_class': 'D', 'division_point': 640},  # NÎMES OLYMPIQUE
    {'team_id': 1919, 'team_class': 'B', 'division_point': 370},  # US SASSUOLO CALCIO
    {'team_id': 1920, 'team_class': 'D', 'division_point': 600},  # CITTADELLA
    {'team_id': 1921, 'team_class': 'C', 'division_point': 480},  # AL NASSR FC
    {'team_id': 1922, 'team_class': 'A', 'division_point': 340},  # CA HURACÁN
    {'team_id': 1923, 'team_class': 'B', 'division_point': 380},  # AL ITTIHAD CLUB
    {'team_id': 1924, 'team_class': 'C', 'division_point': 530},  # GODOY CRUZ
    {'team_id': 1925, 'team_class': 'C', 'division_point': 530},  # SAN MARTÍN SAN JUAN
    {'team_id': 1926, 'team_class': 'C', 'division_point': 460},  # CA TIGRE
    {'team_id': 1927, 'team_class': 'B', 'division_point': 400},  # CA BANFIELD
    {'team_id': 1929, 'team_class': 'A', 'division_point': 300},  # CA LANÚS
    {'team_id': 1930, 'team_class': 'B', 'division_point': 430},  # ATLÉTICO PARANAENSE
    {'team_id': 1931, 'team_class': 'C', 'division_point': 530},  # CORITIBA FC
    {'team_id': 1936, 'team_class': 'C', 'division_point': 570},  # SPORT RECIFE
    {'team_id': 1937, 'team_class': 'B', 'division_point': 380},  # E.C. VITÓRIA
    {'team_id': 1950, 'team_class': 'C', 'division_point': 520},  # BSC YOUNG BOYS
    {'team_id': 1973, 'team_class': 'D', 'division_point': 640},  # BELENENSES
    {'team_id': 1974, 'team_class': 'B', 'division_point': 370},  # SC BRAGA
    {'team_id': 1976, 'team_class': 'C', 'division_point': 570},  # CS MARITIMO
    {'team_id': 1978, 'team_class': 'C', 'division_point': 570},  # FC PACOS DE FERREIRA
    {'team_id': 1979, 'team_class': 'B', 'division_point': 390},  # RIO AVE FC
    {'team_id': 1981, 'team_class': 'C', 'division_point': 550},  # VITORIA FC
    {'team_id': 2187, 'team_class': 'C', 'division_point': 510},  # GIRONA FC
    {'team_id': 2188, 'team_class': 'B', 'division_point': 370},  # SD HUESCA
    {'team_id': 2191, 'team_class': 'B', 'division_point': 450},  # UNIVERSIDAD CATÓLICA
    {'team_id': 2192, 'team_class': 'B', 'division_point': 430},  # AUDAX ITALIANO
    {'team_id': 2193, 'team_class': 'A', 'division_point': 340},  # ATLÉTICO NACIONAL
    {'team_id': 2208, 'team_class': 'A', 'division_point': 320},  # EVERTON
    {'team_id': 2209, 'team_class': 'C', 'division_point': 520},  # UNIVERSIDAD DE CHILE
    {'team_id': 2216, 'team_class': 'D', 'division_point': 600},  # SPORTING CRISTAL
    {'team_id': 2281, 'team_class': 'D', 'division_point': 660},  # ZOB AHAN FC
    {'team_id': 2287, 'team_class': 'C', 'division_point': 560},  # CLUB ALIANZA LIMA
    {'team_id': 2360, 'team_class': 'A', 'division_point': 330},  # UNIÓN ESPAÑOLA
    {'team_id': 2369, 'team_class': 'D', 'division_point': 600},  # PORTIMONENSE SC
    {'team_id': 2377, 'team_class': 'D', 'division_point': 600},  # NOVARA
    {'team_id': 2382, 'team_class': 'D', 'division_point': 600},  # AVES
    {'team_id': 2383, 'team_class': 'A', 'division_point': 350},  # ESTORIL PRAIA
    {'team_id': 2385, 'team_class': 'C', 'division_point': 570},  # CD FEIRENSE
    {'team_id': 2388, 'team_class': 'C', 'division_point': 550},  # MOREIRENSE FC
    {'team_id': 2393, 'team_class': 'D', 'division_point': 710},  # ALCORCON
    {'team_id': 2398, 'team_class': 'A', 'division_point': 340},  # BALI UNITED FC
    {'team_id': 2399, 'team_class': 'B', 'division_point': 390},  # PERSEBAYA SURABAYA
    {'team_id': 2400, 'team_class': 'B', 'division_point': 430},  # AREMA FC
    {'team_id': 2401, 'team_class': 'D', 'division_point': 650},  # BORNEO FC SAMARINDA
    {'team_id': 2402, 'team_class': 'B', 'division_point': 390},  # DEWA UNITED BANTEN FC
    {'team_id': 2403, 'team_class': 'B', 'division_point': 440},  # PSM MAKASSAR
    {'team_id': 2404, 'team_class': 'A', 'division_point': 350},  # MADURA UNITED
    {'team_id': 2405, 'team_class': 'B', 'division_point': 420},  # PERSIK KEDIRI
    {'team_id': 2406, 'team_class': 'B', 'division_point': 380},  # PERSITA TANGERANG
    {'team_id': 2407, 'team_class': 'A', 'division_point': 340},  # PSS SLEMAN
    {'team_id': 2408, 'team_class': 'C', 'division_point': 490},  # PSIM YOGYAKARTA
    {'team_id': 2409, 'team_class': 'B', 'division_point': 430},  # PERSIJAP JEPARA
    {'team_id': 2451, 'team_class': 'D', 'division_point': 610},  # AC GOIANIENSE
    {'team_id': 2452, 'team_class': 'C', 'division_point': 530},  # AVAI FC
    {'team_id': 2453, 'team_class': 'A', 'division_point': 320},  # EC BAHIA
    {'team_id': 2465, 'team_class': 'C', 'division_point': 530},  # PONTE PRETA
    {'team_id': 2536, 'team_class': 'B', 'division_point': 430},  # CA BELGRANO DE CÓRDOBA
    {'team_id': 2538, 'team_class': 'B', 'division_point': 370},  # CA UNIÓN DE SANTA FE
    {'team_id': 2540, 'team_class': 'A', 'division_point': 330},  # AL AHLI SAUDI FC
    {'team_id': 2541, 'team_class': 'C', 'division_point': 470},  # O'HIGGINS
    {'team_id': 2542, 'team_class': 'D', 'division_point': 650},  # SANTIAGO WANDERERS
    {'team_id': 2543, 'team_class': 'B', 'division_point': 410},  # DEPORTES IQUIQUE
    {'team_id': 2545, 'team_class': 'A', 'division_point': 340},  # HUACHIPATO
    {'team_id': 2547, 'team_class': 'D', 'division_point': 620},  # ANTOFAGASTA
    {'team_id': 2548, 'team_class': 'B', 'division_point': 390},  # PALESTINO
    {'team_id': 2551, 'team_class': 'B', 'division_point': 380},  # UNIV. CONCEPCIÓN
    {'team_id': 2554, 'team_class': 'D', 'division_point': 660},  # BRISBANE ROAR FC
    {'team_id': 2567, 'team_class': 'D', 'division_point': 660},  # LEKHWIYA SC
    {'team_id': 2576, 'team_class': 'D', 'division_point': 660},  # AL FATEH SC
    {'team_id': 2580, 'team_class': 'D', 'division_point': 660},  # AL TAAWON FC
    {'team_id': 2587, 'team_class': 'D', 'division_point': 660},  # FK LOKOMOTIV TASHKENT
    {'team_id': 2610, 'team_class': 'D', 'division_point': 650},  # HUDDERSFIELD TOWN
    {'team_id': 2611, 'team_class': 'D', 'division_point': 690},  # GAZELEC FC AJACCIO
    {'team_id': 2612, 'team_class': 'D', 'division_point': 620},  # PRO VERCELLI
    {'team_id': 2614, 'team_class': 'C', 'division_point': 500},  # CD TONDELA
    {'team_id': 2615, 'team_class': 'C', 'division_point': 550},  # CD LUGO
    {'team_id': 2643, 'team_class': 'D', 'division_point': 660},  # MUANG THONG UNITED
    {'team_id': 2689, 'team_class': 'C', 'division_point': 510},  # PERSIB BANDUNG
    {'team_id': 2690, 'team_class': 'B', 'division_point': 420},  # PERSIJA JAKARTA
    {'team_id': 2691, 'team_class': 'B', 'division_point': 420},  # BHAYANGKARA LAMPUNG FC
    {'team_id': 2692, 'team_class': 'B', 'division_point': 420},  # GARUDAYAKSA FC
    {'team_id': 2693, 'team_class': 'B', 'division_point': 370},  # ISENMULANG KALTENG FC
    {'team_id': 2697, 'team_class': 'B', 'division_point': 440},  # JAVA UNITED FC
    {'team_id': 2708, 'team_class': 'D', 'division_point': 630},  # CURICÓ UNIDO
    {'team_id': 2714, 'team_class': 'D', 'division_point': 600},  # SAN LUIS
    {'team_id': 2719, 'team_class': 'A', 'division_point': 340},  # ATLÉTICO TUCUMÁN
    {'team_id': 2722, 'team_class': 'C', 'division_point': 480},  # CSD DEFENSA Y JUSTICIA
    {'team_id': 2729, 'team_class': 'D', 'division_point': 690},  # CA PATRONATO
    {'team_id': 4071, 'team_class': 'B', 'division_point': 380},  # AFC BOURNEMOUTH
    {'team_id': 4075, 'team_class': 'D', 'division_point': 630},  # CARPI FC
    {'team_id': 4085, 'team_class': 'D', 'division_point': 650},  # GD CHAVES
    {'team_id': 4090, 'team_class': 'D', 'division_point': 630},  # FC BARCELONA B
    {'team_id': 4094, 'team_class': 'D', 'division_point': 660},  # SHANGHAI SIPG FC
    {'team_id': 4108, 'team_class': 'C', 'division_point': 530},  # CHAPECOENSE
    {'team_id': 4113, 'team_class': 'D', 'division_point': 660},  # W. SYDNEY WANDERERS
    {'team_id': 4123, 'team_class': 'B', 'division_point': 430},  # FC METZ
    {'team_id': 4141, 'team_class': 'B', 'division_point': 430},  # US AVELLINO
    {'team_id': 4145, 'team_class': 'B', 'division_point': 420},  # DEPORTIVO ALAVÉS
    {'team_id': 4146, 'team_class': 'B', 'division_point': 430},  # SD EIBAR
    {'team_id': 4147, 'team_class': 'D', 'division_point': 650},  # CD TENERIFE
    {'team_id': 4174, 'team_class': 'D', 'division_point': 660},  # ULSAN HYUNDAI HORANG-I
    {'team_id': 4176, 'team_class': 'D', 'division_point': 660},  # AL AHLI FC DUBAI
    {'team_id': 4180, 'team_class': 'A', 'division_point': 340},  # BRENTFORD FC
    {'team_id': 4192, 'team_class': 'B', 'division_point': 370},  # PRESTON NORTH END
    {'team_id': 4194, 'team_class': 'B', 'division_point': 370},  # SHEFFIELD UNITED
    {'team_id': 4200, 'team_class': 'C', 'division_point': 510},  # AMIENS SC
    {'team_id': 4202, 'team_class': 'D', 'division_point': 630},  # BOURG EN BRESSE 01
    {'team_id': 4210, 'team_class': 'D', 'division_point': 670},  # US ORLEANS
    {'team_id': 4213, 'team_class': 'A', 'division_point': 320},  # RC STRASBOURG ALSACE
    {'team_id': 4220, 'team_class': 'B', 'division_point': 410},  # BRISTOL CITY
    {'team_id': 4229, 'team_class': 'A', 'division_point': 350},  # VENEZIA FC
    {'team_id': 4230, 'team_class': 'A', 'division_point': 320},  # VIRTUS ENTELLA
    {'team_id': 4232, 'team_class': 'D', 'division_point': 590},  # BENEVENTO CALCIO
    {'team_id': 4234, 'team_class': 'A', 'division_point': 300},  # FROSINONE CALCIO
    {'team_id': 4240, 'team_class': 'C', 'division_point': 580},  # AC PERUGIA
    {'team_id': 4244, 'team_class': 'D', 'division_point': 630},  # US SALERNITANA
    {'team_id': 4252, 'team_class': 'A', 'division_point': 340},  # CULTURAL LEONESA
    {'team_id': 4260, 'team_class': 'C', 'division_point': 500},  # REAL OVIEDO
    {'team_id': 4272, 'team_class': 'B', 'division_point': 390},  # CD LEGANÉS
    {'team_id': 4288, 'team_class': 'C', 'division_point': 550},  # GIRONA FC
    {'team_id': 4298, 'team_class': 'B', 'division_point': 450},  # RCD MALLORCA
    {'team_id': 4302, 'team_class': 'A', 'division_point': 310},  # ALBACETE BALOMPIÉ
    {'team_id': 4308, 'team_class': 'B', 'division_point': 420},  # CÁDIZ CF
    {'team_id': 4314, 'team_class': 'D', 'division_point': 600},  # SD HUESCA
    {'team_id': 4320, 'team_class': 'D', 'division_point': 670},  # SEVILLA ATLÉTICO
    {'team_id': 4321, 'team_class': 'D', 'division_point': 680},  # DEPORTES TEMUCO
    {'team_id': 4323, 'team_class': 'D', 'division_point': 680},  # BOAVISTA FC
    {'team_id': 4910, 'team_class': 'A', 'division_point': 340},  # AL HILAL SFC
    {'team_id': 4923, 'team_class': 'D', 'division_point': 630},  # SPAL
    {'team_id': 4929, 'team_class': 'C', 'division_point': 570},  # FOGGIA CALCIO
    {'team_id': 4951, 'team_class': 'D', 'division_point': 660},  # PERSEPOLIS FC
    {'team_id': 4953, 'team_class': 'D', 'division_point': 660},  # AL WAHDA FC (ABU DHABI)
    {'team_id': 4971, 'team_class': 'D', 'division_point': 660},  # ML RETIRE TEAM
    {'team_id': 4999, 'team_class': 'D', 'division_point': 590},  # GUILLERMO BROWN
    {'team_id': 5010, 'team_class': 'E', 'division_point': 750},  # RASEN BALLSPORT LEIPZIG
    {'team_id': 5016, 'team_class': 'D', 'division_point': 650},  # BURTON ALBION
    {'team_id': 5046, 'team_class': 'B', 'division_point': 390},  # CA TALLERES DE CÓRDOBA
    {'team_id': 5060, 'team_class': 'C', 'division_point': 470},  # RB BRAGANTINO
    {'team_id': 5100, 'team_class': 'C', 'division_point': 550},  # QUEVILLY ROUEN
    {'team_id': 5129, 'team_class': 'D', 'division_point': 660},  # WORLD SELECTION
    {'team_id': 5132, 'team_class': 'D', 'division_point': 660},  # ADELAIDE UNITED FC
    {'team_id': 5133, 'team_class': 'D', 'division_point': 660},  # EASTERN SC
    {'team_id': 5134, 'team_class': 'D', 'division_point': 660},  # ESTEGHLAL KHUZESTAN
    {'team_id': 5135, 'team_class': 'D', 'division_point': 660},  # JEJU UNITED FC
    {'team_id': 5189, 'team_class': 'D', 'division_point': 620},  # SK SLAVIA PRAHA
]
