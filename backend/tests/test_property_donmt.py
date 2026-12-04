from app.property_donmt import parse_cards


def card(district='Район Октябрьский',deal='pokupka',host='donmt.ru'):
    return f'''<div class="object-card"><a class="title" href="https://{host}/kommerciya/{deal}/123">коммерческая Ленина проспект, 46</a>
    <span class="price">25 000 000 ₽</span><span><i class="char-district"></i>{district}</span>
    <span><i class="char-space"></i>Площадь: 140 м²</span><span><i class="char-floor"></i>1 из 1</span></div>'''.encode()


def test_observed_sale_card_extracts_quote_without_guessing_coordinates():
    rows=parse_cards(card(),'2026-10-12')
    assert len(rows)==1 and rows[0]['price_rub']==25000000
    assert rows[0]['area_m2']==140 and rows[0]['deal_type']=='sale'
    assert rows[0]['floor']==1 and rows[0]['coordinate_status']=='unresolved'
    assert rows[0]['availability']=='unknown'


def test_other_city_or_foreign_link_cannot_enter_rostov_feed():
    assert not parse_cards(card(district='Батайск г.'),'2026-10-12')
    assert not parse_cards(card(host='other.example'),'2026-10-12')


def test_rental_period_is_not_assumed():
    row=parse_cards(card(deal='arenda'),'2026-10-12')[0]
    assert row['rent_period'] is None and row['deal_type']=='rent'
