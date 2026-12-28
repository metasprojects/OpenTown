"""What a shop sells, from the map data (OpenStreetMap shop=, cuisine=; the kind Overture gives), as a word for its sign in the
language of the place. Only the trade is real: names on signs stay invented, no brand is ever read."""
from __future__ import annotations

import json
import re

LANGS = ("en", "fr", "de", "es", "it", "pt", "nl", "ja")
TABLE = [                                                 # what the data says; the word in each language of LANGS
    ("pizza", "PIZZA PIZZA PIZZA PIZZA PIZZERIA PIZZARIA PIZZA PIZZA"),
    ("sushi", "SUSHI SUSHI SUSHI SUSHI SUSHI SUSHI SUSHI SUSHI"),
    ("ramen|noodle", "NOODLES NOUILLES NUDELN FIDEOS NOODLES NOODLES NOEDELS RAMEN"),
    ("burger", "BURGERS BURGERS BURGER BURGERS BURGER BURGERS BURGERS BURGER"),
    ("kebab|turkish", "KEBAB KEBAB DONER KEBAB KEBAB KEBAB KEBAB KEBAB"),
    ("vietnamese", "PHO PHO PHO PHO PHO PHO PHO PHO"),
    ("thai", "THAI THAI THAI THAI THAI THAI THAI THAI"),
    ("indian|curry", "CURRY CURRY CURRY CURRY CURRY CARIL CURRY CURRY"),
    ("mexican|taco", "TACOS TACOS TACOS TACOS TACOS TACOS TACOS TACOS"),
    ("barbecue|korean", "BARBECUE GRILLADES GRILL ASADOR GRIGLIA GRELHA GRILL YAKINIKU"),
    ("chicken", "CHICKEN POULET HAHNCHEN POLLO POLLO FRANGO KIP YAKITORI"),
    ("steak", "STEAKS GRILLADES STEAKS ASADOR BISTECCHE BIFES STEAKS STEAK"),
    ("seafood|fish", "FISH POISSON FISCH PESCADO PESCE PEIXE VIS SAKANA"),
    ("ice_cream|gelato|frozen_yog", "ICE CREAM/GLACES/EIS/HELADOS/GELATO/GELADOS/IJS/ICE CREAM"),
    ("donut|doughnut", "DONUTS BEIGNETS KRAPFEN ROSQUILLAS CIAMBELLE DONUTS DONUTS DONUTS"),
    ("bagel|sandwich|deli", "SANDWICHES SANDWICHS IMBISS BOCADILLOS PANINI SANDES BROODJES SANDO"),
    ("crepe", "CREPES CREPERIE CREPES CREPES CREPES CREPES CREPES CREPES"),
    ("bubble_tea|shop=tea|tea_room|cuisine=tea$", "TEA/THE/TEE/TE/TE/CHA/THEE/OCHA"),
    ("italian|pasta", "PASTA PATES PASTA PASTA TRATTORIA MASSAS PASTA PASTA"),
    ("chinese|asian", "DUMPLINGS WOK WOK WOK WOK WOK WOK GYOZA"),
    ("bakery|pastry|cake|macaron", "BAKERY BOULANGERIE BAECKEREI PANADERIA PANIFICIO PADARIA BAKKERIJ BAKERY"),
    ("coffee|cafe$", "COFFEE CAFE CAFE CAFE CAFFE CAFE KOFFIE COFFEE"),
    ("wine|enoteca", "WINE CAVE WEIN VINOS ENOTECA VINHOS WIJN WINE"),
    ("brewery|beer|pub", "BEER BIERES BIER CERVEZA BIRRA CERVEJA BIER BEER"),
    ("cocktail", "COCKTAILS COCKTAILS COCKTAILS COCTELES COCKTAIL COCKTAILS COCKTAILS COCKTAIL"),
    ("shop=clothes|clothing|fashion|apparel|boutique", "CLOTHES MODE MODE ROPA MODA MODA KLEDING FASHION"),
    ("shoe", "SHOES CHAUSSURES SCHUHE ZAPATOS SCARPE SAPATOS SCHOENEN SHOES"),
    ("jewel|watch", "JEWELRY BIJOUX SCHMUCK JOYERIA GIOIELLI JOIAS JUWELIER JEWELRY"),
    ("book", "BOOKS LIBRAIRIE BUECHER LIBROS LIBRI LIVROS BOEKEN BOOKS"),
    ("hairdresser|hair_salon", "HAIR COIFFEUR FRISEUR PELUQUERIA PARRUCCHIERE CABELEIREIRO KAPPER HAIR"),
    ("barber", "BARBER BARBIER BARBIER BARBERIA BARBIERE BARBEARIA BARBIER BARBER"),
    ("beauty|cosmetic|perfum|nail", "BEAUTY BEAUTE KOSMETIK BELLEZA BELLEZZA BELEZA SCHOONHEID BEAUTY"),
    ("tattoo", "TATTOO TATOUAGE TATTOO TATUAJES TATUAGGI TATUAGENS TATTOO TATTOO"),
    ("florist|flower", "FLOWERS FLEURS BLUMEN FLORES FIORI FLORES BLOEMEN HANA"),
    ("butcher", "BUTCHER BOUCHERIE METZGEREI CARNICERIA MACELLERIA TALHO SLAGER NIKU"),
    ("greengrocer|fruit", "FRUIT PRIMEURS OBST FRUTERIA FRUTTA FRUTAS GROENTE FRUIT"),
    ("cheese", "CHEESE FROMAGERIE KASE QUESOS FORMAGGI QUEIJOS KAAS CHEESE"),
    ("chocolate|confection|candy", "CANDY CHOCOLATS SUSSES DULCES CIOCCOLATO DOCES SNOEP OKASHI"),
    ("supermarket|convenience|grocery|food_and_bev", "GROCERY EPICERIE LEBENSMITTEL ALIMENTACION ALIMENTARI MERCEARIA LEVENSMIDDEL SHOTEN"),
    ("pharmacy|chemist|drug", "PHARMACY PHARMACIE APOTHEKE FARMACIA FARMACIA FARMACIA APOTHEEK KUSURI"),
    ("optician|eyewear", "GLASSES OPTICIEN OPTIKER OPTICA OTTICA OCULISTA OPTICIEN MEGANE"),
    ("bicycle|bike", "BIKES VELOS RADER BICIS BICICLETTE BICICLETAS FIETSEN BIKES"),
    ("furniture|interior|carpet|houseware|kitchen$", "FURNITURE MEUBLES MOBEL MUEBLES MOBILI MOVEIS MEUBELS KAGU"),
    ("hardware|doityourself|tool", "HARDWARE QUINCAILLERIE WERKZEUG FERRETERIA FERRAMENTA FERRAGENS IJZERWAREN KANAMONO"),
    ("antique|second_hand|thrift|collector|vintage", "ANTIQUES BROCANTE ANTIK ANTIGUO ANTICHITA VELHARIAS ANTIEK ANTIQUES"),
    ("toy|hobby|game", "TOYS JOUETS SPIELZEUG JUGUETES GIOCATTOLI BRINQUEDOS SPEELGOED TOYS"),
    ("music|record", "RECORDS DISQUES PLATTEN DISCOS DISCHI DISCOS PLATEN RECORDS"),
    ("tobacco|smoke", "TOBACCO TABAC TABAK TABACOS TABACCHI TABACARIA TABAK TABAKO"),
    ("gift|souvenir", "GIFTS CADEAUX GESCHENKE REGALOS REGALI PRENDAS CADEAUS GIFTS"),
    ("stationery|copyshop|print|frame", "PRINTS PAPETERIE PAPIER PAPELERIA CARTOLERIA PAPELARIA PAPIER PAPER"),
    ("pet", "PETS ANIMALERIE TIERE MASCOTAS ANIMALI ANIMAIS DIEREN PETS"),
    ("laundry|dry_cleaning", "LAUNDRY LAVERIE WASCHSALON LAVANDERIA LAVANDERIA LAVANDARIA WASSERETTE LAUNDRY"),
    ("tailor|sewing|fabric", "TAILOR TAILLEUR SCHNEIDER SASTRE SARTORIA ALFAIATE KLEERMAKER TAILOR"),
    ("mobile_phone|electronics|computer", "PHONES TELEPHONES HANDYS MOVILES TELEFONIA TELEMOVEIS TELEFOONS DENKI"),
    ("bank|atm", "BANK BANQUE BANK BANCO BANCA BANCO BANK BANK"),
    ("shop=art|gallery", "GALLERY GALERIE GALERIE GALERIA GALLERIA GALERIA GALERIE GALLERY"),
    ("sport", "SPORTS SPORTS SPORT DEPORTES SPORT DESPORTO SPORT SPORTS"),
]
TABLE = [(re.compile(r), dict(zip(LANGS, w.split("/") if "/" in w else w.split()))) for r, w in TABLE]
assert all(len(w) == len(LANGS) and max(map(len, w.values())) <= 13 for _, w in TABLE)


def words_of(text):
    """{language: word} for 'shop=books', 'cuisine=pizza', 'pizza_restaurant'; None when it is nothing special."""
    return next((w for r, w in TABLE if r.search(text)), None)


def of_tags(t):
    for key in ("cuisine", "shop", "amenity"):
        for v in (t.get(key) or "").lower().split(";"):
            w = words_of(f"{key}={v.strip()}") if v else None
            if w:
                return w
    return None


def known(area, elements, way_geom):
    """[(x, z, {language: word})] of everything the data knows the trade of."""
    out = []
    for e in elements:
        t = e.get("tags") or {}
        if not (t.get("shop") or t.get("cuisine") or t.get("amenity") in ("cafe", "bar", "pub", "pharmacy", "bank", "ice_cream")):
            continue
        w = of_tags(t)
        if not w:
            continue
        if e["type"] == "node":
            out.append((*area.P(e["lon"], e["lat"]), w))
        else:
            g = way_geom(area, e)
            if g is not None and not g.is_empty:
                out.append((g.centroid.x, g.centroid.y, w))
    f = area.d / "places.json"
    for p in json.loads(f.read_text(encoding="utf-8")) if f.exists() else []:
        w = words_of(p.get("cat") or p.get("kind") or "") if (p.get("conf") or 0) >= 0.6 and p.get("status") != "permanently_closed" else None
        if w:
            q = area.P(*p["g"]["coordinates"][:2])
            if not any(o[2] is w and abs(o[0] - q[0]) < 18 and abs(o[1] - q[1]) < 18 for o in out):        # both sources know this one
                out.append((*q, w))
    return out
