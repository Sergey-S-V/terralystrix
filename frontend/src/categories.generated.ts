// Generated from backend/app/category_registry.json; edit that file only.
export enum Category {
  RETAIL = "retail",
  GROCERY = "grocery",
  BAKERY = "bakery",
  BUTCHER = "butcher",
  FISH = "fish",
  CONFECTIONERY = "confectionery",
  ALCOHOL = "alcohol",
  FLOWERS = "flowers",
  PET_SHOP = "pet_shop",
  CLOTHES = "clothes",
  SHOES = "shoes",
  CHILDREN_GOODS = "children_goods",
  COSMETICS = "cosmetics",
  ELECTRONICS = "electronics",
  MOBILE_PHONE = "mobile_phone",
  FURNITURE = "furniture",
  HARDWARE = "hardware",
  BOOKS = "books",
  JEWELRY = "jewelry",
  SPORT_GOODS = "sport_goods",
  FOOD = "food",
  COFFEE = "coffee",
  RESTAURANT = "restaurant",
  FAST_FOOD = "fast_food",
  PIZZA = "pizza",
  SUSHI = "sushi",
  CANTEEN = "canteen",
  BAR = "bar",
  SERVICES = "services",
  PICKUP_POINT = "pickup_point",
  PARCEL_LOCKER = "parcel_locker",
  BEAUTY = "beauty",
  HAIRDRESSER = "hairdresser",
  BARBERSHOP = "barbershop",
  NAILS = "nails",
  DRY_CLEANING = "dry_cleaning",
  REPAIR = "repair",
  TAILOR = "tailor",
  SHOE_REPAIR = "shoe_repair",
  PHOTO = "photo",
  POST = "post",
  HEALTH = "health",
  PHARMACY = "pharmacy",
  CLINIC = "clinic",
  DENTIST = "dentist",
  LABORATORY = "laboratory",
  OPTICS = "optics",
  VETERINARY = "veterinary",
  HOSPITAL = "hospital",
  EDUCATION = "education",
  KINDERGARTEN = "kindergarten",
  SCHOOL = "school",
  UNIVERSITY = "university",
  TUTORING = "tutoring",
  LANGUAGE_SCHOOL = "language_school",
  CHILDREN_CENTER = "children_center",
  DRIVING_SCHOOL = "driving_school",
  SPORT = "sport",
  FITNESS = "fitness",
  YOGA = "yoga",
  DANCE = "dance",
  SWIMMING = "swimming",
  AUTO = "auto",
  CAR_SERVICE = "car_service",
  CAR_WASH = "car_wash",
  TYRES = "tyres",
  CAR_PARTS = "car_parts",
  CAR_DEALER = "car_dealer",
  FUEL = "fuel",
  ENTERTAINMENT = "entertainment",
  CINEMA = "cinema",
  BOWLING = "bowling",
  CHILDREN_PLAY = "children_play",
  ACCOMMODATION = "accommodation",
  HOTEL = "hotel",
  HOSTEL = "hostel",
  OFFICE = "office",
  BUSINESS_CENTER = "business_center",
  BANK = "bank",
  REAL_ESTATE = "real_estate",
  LEGAL = "legal",
  ACCOUNTING = "accounting",
  TRANSPORT = "transport",
  BUS_STATION = "bus_station",
  RAILWAY_STATION = "railway_station",
  TAXI = "taxi",
}
export const categoryRegistry = {
  "version": "categories/2-all-models",
  "categories": [
    {
      "id": "retail",
      "label": "Торговля",
      "parent": null,
      "color": "#a86d39",
      "financial_model": true
    },
    {
      "id": "grocery",
      "label": "Продуктовые магазины",
      "parent": "retail",
      "osm": {
        "shop": [
          "supermarket",
          "convenience",
          "grocery"
        ]
      },
      "taxonomy": [
        "grocery_store",
        "supermarket",
        "convenience_store"
      ],
      "terms": [
        "продуктовый магазин",
        "супермаркет"
      ],
      "financial_model": true,
      "color": "#56882e"
    },
    {
      "id": "bakery",
      "label": "Пекарни",
      "parent": "retail",
      "osm": {
        "shop": [
          "bakery"
        ]
      },
      "taxonomy": [
        "bakery"
      ],
      "terms": [
        "пекарня",
        "булочная"
      ],
      "color": "#a839a3",
      "financial_model": true
    },
    {
      "id": "butcher",
      "label": "Мясные магазины",
      "parent": "retail",
      "osm": {
        "shop": [
          "butcher"
        ]
      },
      "taxonomy": [
        "butcher"
      ],
      "terms": [
        "мясной магазин"
      ],
      "color": "#82a839",
      "financial_model": true
    },
    {
      "id": "fish",
      "label": "Рыбные магазины",
      "parent": "retail",
      "osm": {
        "shop": [
          "seafood"
        ]
      },
      "terms": [
        "рыбный магазин"
      ],
      "color": "#3962a8",
      "financial_model": true
    },
    {
      "id": "confectionery",
      "label": "Кондитерские",
      "parent": "retail",
      "osm": {
        "shop": [
          "confectionery",
          "chocolate"
        ]
      },
      "taxonomy": [
        "candy_store"
      ],
      "terms": [
        "кондитерская"
      ],
      "color": "#a83941",
      "financial_model": true
    },
    {
      "id": "alcohol",
      "label": "Алкомаркеты",
      "parent": "retail",
      "osm": {
        "shop": [
          "alcohol",
          "wine",
          "beverages"
        ]
      },
      "taxonomy": [
        "liquor_store"
      ],
      "terms": [
        "алкомаркет",
        "магазин алкогольных напитков"
      ],
      "color": "#39a851",
      "financial_model": true
    },
    {
      "id": "flowers",
      "label": "Цветочные магазины",
      "parent": "retail",
      "osm": {
        "shop": [
          "florist"
        ]
      },
      "taxonomy": [
        "florist"
      ],
      "terms": [
        "цветочный магазин",
        "магазин цветов"
      ],
      "color": "#7239a8",
      "financial_model": true
    },
    {
      "id": "pet_shop",
      "label": "Зоомагазины",
      "parent": "retail",
      "osm": {
        "shop": [
          "pet"
        ]
      },
      "taxonomy": [
        "pet_store"
      ],
      "terms": [
        "зоомагазин"
      ],
      "color": "#a89239",
      "financial_model": true
    },
    {
      "id": "clothes",
      "label": "Одежда",
      "parent": "retail",
      "osm": {
        "shop": [
          "clothes",
          "fashion"
        ]
      },
      "taxonomy": [
        "clothing_store"
      ],
      "terms": [
        "магазин одежды"
      ],
      "color": "#399ea8",
      "financial_model": true
    },
    {
      "id": "shoes",
      "label": "Обувь",
      "parent": "retail",
      "osm": {
        "shop": [
          "shoes"
        ]
      },
      "taxonomy": [
        "shoe_store"
      ],
      "terms": [
        "магазин обуви"
      ],
      "color": "#a8397e",
      "financial_model": true
    },
    {
      "id": "children_goods",
      "label": "Детские товары и игрушки",
      "parent": "retail",
      "osm": {
        "shop": [
          "toys",
          "baby_goods"
        ]
      },
      "taxonomy": [
        "toy_store",
        "baby_goods_store"
      ],
      "terms": [
        "детские товары",
        "магазин игрушек"
      ],
      "color": "#5da839",
      "financial_model": true
    },
    {
      "id": "cosmetics",
      "label": "Косметика и бытовая химия",
      "parent": "retail",
      "osm": {
        "shop": [
          "cosmetics",
          "chemist"
        ]
      },
      "taxonomy": [
        "cosmetics_store"
      ],
      "terms": [
        "магазин косметики",
        "бытовая химия"
      ],
      "color": "#393da8",
      "financial_model": true
    },
    {
      "id": "electronics",
      "label": "Электроника и бытовая техника",
      "parent": "retail",
      "osm": {
        "shop": [
          "electronics",
          "appliance"
        ]
      },
      "taxonomy": [
        "electronics_store",
        "appliance_store"
      ],
      "terms": [
        "магазин электроники",
        "бытовая техника"
      ],
      "color": "#a85639",
      "financial_model": true
    },
    {
      "id": "mobile_phone",
      "label": "Телефоны и связь",
      "parent": "retail",
      "osm": {
        "shop": [
          "mobile_phone"
        ]
      },
      "taxonomy": [
        "mobile_phone_store"
      ],
      "terms": [
        "салон связи"
      ],
      "color": "#39a877",
      "financial_model": true
    },
    {
      "id": "furniture",
      "label": "Мебель",
      "parent": "retail",
      "osm": {
        "shop": [
          "furniture",
          "interior_decoration"
        ]
      },
      "taxonomy": [
        "furniture_store"
      ],
      "terms": [
        "магазин мебели"
      ],
      "color": "#9739a8",
      "financial_model": true
    },
    {
      "id": "hardware",
      "label": "Стройматериалы и товары для дома",
      "parent": "retail",
      "osm": {
        "shop": [
          "hardware",
          "doityourself",
          "houseware"
        ]
      },
      "taxonomy": [
        "hardware_store"
      ],
      "terms": [
        "строительный магазин",
        "стройматериалы"
      ],
      "color": "#99a839",
      "financial_model": true
    },
    {
      "id": "books",
      "label": "Книги и канцелярия",
      "parent": "retail",
      "osm": {
        "shop": [
          "books",
          "stationery"
        ]
      },
      "taxonomy": [
        "book_store",
        "office_supply_store"
      ],
      "terms": [
        "книжный магазин",
        "канцелярские товары"
      ],
      "color": "#3979a8",
      "financial_model": true
    },
    {
      "id": "jewelry",
      "label": "Ювелирные изделия",
      "parent": "retail",
      "osm": {
        "shop": [
          "jewelry",
          "watches"
        ]
      },
      "taxonomy": [
        "jewelry_store"
      ],
      "terms": [
        "ювелирный магазин"
      ],
      "color": "#a83958",
      "financial_model": true
    },
    {
      "id": "sport_goods",
      "label": "Спортивные товары",
      "parent": "retail",
      "osm": {
        "shop": [
          "sports",
          "bicycle"
        ]
      },
      "taxonomy": [
        "sporting_goods_store",
        "bicycle_shop"
      ],
      "terms": [
        "спортивный магазин"
      ],
      "color": "#39a83a",
      "financial_model": true
    },
    {
      "id": "food",
      "label": "Общественное питание",
      "parent": null,
      "financial_model": true,
      "color": "#c79120"
    },
    {
      "id": "coffee",
      "label": "Кофейни",
      "parent": "food",
      "financial_model": true,
      "osm": {
        "amenity": [
          "cafe"
        ],
        "shop": [
          "coffee",
          "cafe"
        ]
      },
      "taxonomy": [
        "cafe",
        "coffee_shop",
        "coffeehouse"
      ],
      "terms": [
        "кофейня"
      ],
      "color": "#b86a31"
    },
    {
      "id": "restaurant",
      "label": "Рестораны",
      "parent": "food",
      "osm": {
        "amenity": [
          "restaurant"
        ]
      },
      "taxonomy": [
        "restaurant"
      ],
      "terms": [
        "ресторан"
      ],
      "color": "#39a89c",
      "financial_model": true
    },
    {
      "id": "fast_food",
      "label": "Быстрое питание",
      "parent": "food",
      "osm": {
        "amenity": [
          "fast_food",
          "food_court"
        ]
      },
      "taxonomy": [
        "fast_food_restaurant",
        "food_court"
      ],
      "terms": [
        "быстрое питание",
        "фастфуд"
      ],
      "color": "#a83995",
      "financial_model": true
    },
    {
      "id": "pizza",
      "label": "Пиццерии",
      "parent": "food",
      "osm": {
        "cuisine": [
          "pizza"
        ]
      },
      "taxonomy": [
        "pizza_restaurant"
      ],
      "terms": [
        "пиццерия"
      ],
      "color": "#74a839",
      "financial_model": true
    },
    {
      "id": "sushi",
      "label": "Суши-бары",
      "parent": "food",
      "osm": {
        "cuisine": [
          "sushi"
        ]
      },
      "taxonomy": [
        "sushi_restaurant"
      ],
      "terms": [
        "суши-бар"
      ],
      "color": "#3954a8",
      "financial_model": true
    },
    {
      "id": "canteen",
      "label": "Столовые",
      "parent": "food",
      "osm": {
        "amenity": [
          "canteen"
        ]
      },
      "taxonomy": [
        "cafeteria"
      ],
      "terms": [
        "столовая"
      ],
      "color": "#a83f39",
      "financial_model": true
    },
    {
      "id": "bar",
      "label": "Бары и пабы",
      "parent": "food",
      "osm": {
        "amenity": [
          "bar",
          "pub"
        ]
      },
      "taxonomy": [
        "bar",
        "pub"
      ],
      "terms": [
        "бар",
        "паб"
      ],
      "color": "#39a860",
      "financial_model": true
    },
    {
      "id": "services",
      "label": "Услуги",
      "parent": null,
      "color": "#8039a8",
      "financial_model": true
    },
    {
      "id": "pickup_point",
      "label": "ПВЗ",
      "parent": "services",
      "financial_model": true,
      "osm": {
        "shop": [
          "outpost",
          "parcel_pickup"
        ],
        "delivery": [
          "pickup",
          "parcel_pickup"
        ]
      },
      "taxonomy": [
        "parcel_pickup",
        "pickup_point"
      ],
      "terms": [
        "пункт выдачи",
        "пвз"
      ],
      "color": "#7564bd"
    },
    {
      "id": "parcel_locker",
      "label": "Постаматы",
      "parent": "services",
      "osm": {
        "amenity": [
          "parcel_locker"
        ]
      },
      "taxonomy": [
        "parcel_locker"
      ],
      "terms": [
        "постамат"
      ],
      "color": "#3990a8",
      "financial_model": true
    },
    {
      "id": "beauty",
      "label": "Салоны красоты",
      "parent": "services",
      "financial_model": true,
      "osm": {
        "shop": [
          "beauty"
        ]
      },
      "taxonomy": [
        "beauty_salon"
      ],
      "terms": [
        "салон красоты"
      ],
      "color": "#bf568b"
    },
    {
      "id": "hairdresser",
      "label": "Парикмахерские",
      "parent": "beauty",
      "osm": {
        "shop": [
          "hairdresser"
        ]
      },
      "taxonomy": [
        "hair_salon"
      ],
      "terms": [
        "парикмахерская"
      ],
      "color": "#4fa839",
      "financial_model": true
    },
    {
      "id": "barbershop",
      "label": "Барбершопы",
      "parent": "beauty",
      "osm": {
        "hairdresser": [
          "barber"
        ]
      },
      "taxonomy": [
        "barber_shop"
      ],
      "terms": [
        "барбершоп"
      ],
      "color": "#4439a8",
      "financial_model": true
    },
    {
      "id": "nails",
      "label": "Маникюр и педикюр",
      "parent": "beauty",
      "osm": {
        "beauty": [
          "nails"
        ]
      },
      "taxonomy": [
        "nail_salon"
      ],
      "terms": [
        "ногтевая студия",
        "маникюр",
        "педикюр"
      ],
      "color": "#a86439",
      "financial_model": true
    },
    {
      "id": "dry_cleaning",
      "label": "Химчистки и прачечные",
      "parent": "services",
      "osm": {
        "shop": [
          "dry_cleaning",
          "laundry"
        ]
      },
      "taxonomy": [
        "dry_cleaner",
        "laundromat"
      ],
      "terms": [
        "химчистка",
        "прачечная"
      ],
      "color": "#39a885",
      "financial_model": true
    },
    {
      "id": "repair",
      "label": "Ремонт техники",
      "parent": "services",
      "osm": {
        "shop": [
          "computer_repair",
          "electronics_repair"
        ]
      },
      "taxonomy": [
        "electronics_repair_shop"
      ],
      "terms": [
        "ремонт техники",
        "ремонт компьютеров",
        "ремонт телефонов"
      ],
      "color": "#a539a8",
      "financial_model": true
    },
    {
      "id": "tailor",
      "label": "Ателье и ремонт одежды",
      "parent": "services",
      "osm": {
        "shop": [
          "tailor"
        ]
      },
      "taxonomy": [
        "tailor"
      ],
      "terms": [
        "ателье",
        "ремонт одежды"
      ],
      "color": "#8ba839",
      "financial_model": true
    },
    {
      "id": "shoe_repair",
      "label": "Ремонт обуви",
      "parent": "services",
      "osm": {
        "craft": [
          "shoemaker"
        ]
      },
      "taxonomy": [
        "shoe_repair_shop"
      ],
      "terms": [
        "ремонт обуви"
      ],
      "color": "#396ba8",
      "financial_model": true
    },
    {
      "id": "photo",
      "label": "Фото и печать",
      "parent": "services",
      "osm": {
        "shop": [
          "photo",
          "copyshop"
        ]
      },
      "taxonomy": [
        "photography_store",
        "print_shop"
      ],
      "terms": [
        "фотосалон",
        "копировальный центр"
      ],
      "color": "#a8394a",
      "financial_model": true
    },
    {
      "id": "post",
      "label": "Почтовые отделения",
      "parent": "services",
      "osm": {
        "amenity": [
          "post_office"
        ]
      },
      "taxonomy": [
        "post_office"
      ],
      "terms": [
        "почтовое отделение"
      ],
      "color": "#39a849",
      "financial_model": true
    },
    {
      "id": "health",
      "label": "Медицина",
      "parent": null,
      "color": "#6939a8",
      "financial_model": true
    },
    {
      "id": "pharmacy",
      "label": "Аптеки",
      "parent": "health",
      "financial_model": true,
      "osm": {
        "amenity": [
          "pharmacy"
        ],
        "healthcare": [
          "pharmacy"
        ]
      },
      "taxonomy": [
        "pharmacy"
      ],
      "terms": [
        "аптека"
      ],
      "color": "#299879"
    },
    {
      "id": "clinic",
      "label": "Клиники и медицинские центры",
      "parent": "health",
      "osm": {
        "amenity": [
          "clinic",
          "doctors"
        ],
        "healthcare": [
          "clinic",
          "doctor"
        ]
      },
      "taxonomy": [
        "medical_clinic"
      ],
      "terms": [
        "медицинский центр",
        "поликлиника",
        "клиника"
      ],
      "color": "#39a7a8",
      "financial_model": true
    },
    {
      "id": "dentist",
      "label": "Стоматологии",
      "parent": "health",
      "osm": {
        "amenity": [
          "dentist"
        ],
        "healthcare": [
          "dentist"
        ]
      },
      "taxonomy": [
        "dentist"
      ],
      "terms": [
        "стоматология"
      ],
      "color": "#a83986",
      "financial_model": true
    },
    {
      "id": "laboratory",
      "label": "Медицинские лаборатории",
      "parent": "health",
      "osm": {
        "healthcare": [
          "laboratory"
        ]
      },
      "taxonomy": [
        "medical_laboratory"
      ],
      "terms": [
        "медицинская лаборатория"
      ],
      "color": "#66a839",
      "financial_model": true
    },
    {
      "id": "optics",
      "label": "Оптика",
      "parent": "health",
      "osm": {
        "shop": [
          "optician"
        ]
      },
      "taxonomy": [
        "optician"
      ],
      "terms": [
        "салон оптики"
      ],
      "color": "#3945a8",
      "financial_model": true
    },
    {
      "id": "veterinary",
      "label": "Ветеринарные клиники",
      "parent": "health",
      "osm": {
        "amenity": [
          "veterinary"
        ]
      },
      "taxonomy": [
        "veterinarian"
      ],
      "terms": [
        "ветеринарная клиника"
      ],
      "color": "#a84d39",
      "financial_model": true
    },
    {
      "id": "hospital",
      "label": "Больницы",
      "parent": "health",
      "osm": {
        "amenity": [
          "hospital"
        ]
      },
      "taxonomy": [
        "hospital"
      ],
      "terms": [
        "больница"
      ],
      "color": "#39a86e",
      "financial_model": true
    },
    {
      "id": "education",
      "label": "Образование и дети",
      "parent": null,
      "color": "#8e39a8",
      "financial_model": true
    },
    {
      "id": "kindergarten",
      "label": "Детские сады",
      "parent": "education",
      "osm": {
        "amenity": [
          "kindergarten"
        ]
      },
      "taxonomy": [
        "preschool"
      ],
      "terms": [
        "детский сад"
      ],
      "color": "#a2a839",
      "financial_model": true
    },
    {
      "id": "school",
      "label": "Школы",
      "parent": "education",
      "osm": {
        "amenity": [
          "school"
        ]
      },
      "taxonomy": [
        "school",
        "elementary_school",
        "high_school"
      ],
      "terms": [
        "школа"
      ],
      "color": "#3982a8",
      "financial_model": true
    },
    {
      "id": "university",
      "label": "Вузы и колледжи",
      "parent": "education",
      "osm": {
        "amenity": [
          "university",
          "college"
        ]
      },
      "taxonomy": [
        "college_university"
      ],
      "terms": [
        "университет",
        "колледж"
      ],
      "color": "#a83961",
      "financial_model": true
    },
    {
      "id": "tutoring",
      "label": "Учебные центры и репетиторы",
      "parent": "education",
      "osm": {
        "amenity": [
          "prep_school"
        ]
      },
      "taxonomy": [
        "tutoring_center"
      ],
      "terms": [
        "учебный центр",
        "репетиторский центр"
      ],
      "color": "#41a839",
      "financial_model": true
    },
    {
      "id": "language_school",
      "label": "Языковые школы",
      "parent": "education",
      "osm": {
        "amenity": [
          "language_school"
        ]
      },
      "taxonomy": [
        "language_school"
      ],
      "terms": [
        "языковая школа",
        "школа иностранных языков"
      ],
      "color": "#5239a8",
      "financial_model": true
    },
    {
      "id": "children_center",
      "label": "Детские развивающие центры",
      "parent": "education",
      "taxonomy": [
        "childcare"
      ],
      "terms": [
        "детский развивающий центр",
        "центр развития ребёнка"
      ],
      "color": "#a87339",
      "financial_model": true
    },
    {
      "id": "driving_school",
      "label": "Автошколы",
      "parent": "education",
      "osm": {
        "amenity": [
          "driving_school"
        ]
      },
      "taxonomy": [
        "driving_school"
      ],
      "terms": [
        "автошкола"
      ],
      "color": "#39a893",
      "financial_model": true
    },
    {
      "id": "sport",
      "label": "Спорт",
      "parent": null,
      "color": "#a8399d",
      "financial_model": true
    },
    {
      "id": "fitness",
      "label": "Фитнес-клубы",
      "parent": "sport",
      "osm": {
        "leisure": [
          "fitness_centre"
        ]
      },
      "taxonomy": [
        "fitness_center"
      ],
      "terms": [
        "фитнес-клуб",
        "фитнес-центр"
      ],
      "color": "#7da839",
      "financial_model": true
    },
    {
      "id": "yoga",
      "label": "Йога и пилатес",
      "parent": "sport",
      "osm": {
        "sport": [
          "yoga"
        ]
      },
      "taxonomy": [
        "yoga_studio"
      ],
      "terms": [
        "йога",
        "пилатес"
      ],
      "color": "#395ca8",
      "financial_model": true
    },
    {
      "id": "dance",
      "label": "Танцевальные студии",
      "parent": "sport",
      "osm": {
        "leisure": [
          "dance"
        ]
      },
      "taxonomy": [
        "dance_studio"
      ],
      "terms": [
        "танцевальная студия",
        "школа танцев"
      ],
      "color": "#a8393c",
      "financial_model": true
    },
    {
      "id": "swimming",
      "label": "Бассейны",
      "parent": "sport",
      "osm": {
        "leisure": [
          "swimming_pool"
        ]
      },
      "taxonomy": [
        "swimming_pool"
      ],
      "terms": [
        "бассейн"
      ],
      "color": "#39a857",
      "financial_model": true
    },
    {
      "id": "auto",
      "label": "Авто",
      "parent": null,
      "color": "#7739a8",
      "financial_model": true
    },
    {
      "id": "car_service",
      "label": "Автосервисы",
      "parent": "auto",
      "osm": {
        "shop": [
          "car_repair"
        ]
      },
      "taxonomy": [
        "auto_repair"
      ],
      "terms": [
        "автосервис",
        "авторемонт"
      ],
      "color": "#a89839",
      "financial_model": true
    },
    {
      "id": "car_wash",
      "label": "Автомойки",
      "parent": "auto",
      "osm": {
        "amenity": [
          "car_wash"
        ]
      },
      "taxonomy": [
        "car_wash"
      ],
      "terms": [
        "автомойка"
      ],
      "color": "#3999a8",
      "financial_model": true
    },
    {
      "id": "tyres",
      "label": "Шиномонтаж и шины",
      "parent": "auto",
      "osm": {
        "shop": [
          "tyres"
        ]
      },
      "taxonomy": [
        "tire_shop"
      ],
      "terms": [
        "шиномонтаж"
      ],
      "color": "#a83978",
      "financial_model": true
    },
    {
      "id": "car_parts",
      "label": "Автозапчасти",
      "parent": "auto",
      "osm": {
        "shop": [
          "car_parts"
        ]
      },
      "taxonomy": [
        "auto_parts_store"
      ],
      "terms": [
        "автозапчасти"
      ],
      "color": "#58a839",
      "financial_model": true
    },
    {
      "id": "car_dealer",
      "label": "Автосалоны",
      "parent": "auto",
      "osm": {
        "shop": [
          "car"
        ]
      },
      "taxonomy": [
        "car_dealership"
      ],
      "terms": [
        "автосалон"
      ],
      "color": "#3b39a8",
      "financial_model": true
    },
    {
      "id": "fuel",
      "label": "АЗС",
      "parent": "auto",
      "osm": {
        "amenity": [
          "fuel"
        ]
      },
      "taxonomy": [
        "gas_station"
      ],
      "terms": [
        "азс",
        "автозаправочная станция"
      ],
      "color": "#a85c39",
      "financial_model": true
    },
    {
      "id": "entertainment",
      "label": "Отдых и развлечения",
      "parent": null,
      "color": "#39a87c",
      "financial_model": true
    },
    {
      "id": "cinema",
      "label": "Кинотеатры",
      "parent": "entertainment",
      "osm": {
        "amenity": [
          "cinema"
        ]
      },
      "taxonomy": [
        "movie_theater"
      ],
      "terms": [
        "кинотеатр"
      ],
      "color": "#9c39a8",
      "financial_model": true
    },
    {
      "id": "bowling",
      "label": "Боулинг и бильярд",
      "parent": "entertainment",
      "osm": {
        "leisure": [
          "bowling_alley"
        ]
      },
      "taxonomy": [
        "bowling_alley",
        "pool_hall"
      ],
      "terms": [
        "боулинг",
        "бильярд"
      ],
      "color": "#94a839",
      "financial_model": true
    },
    {
      "id": "children_play",
      "label": "Детские игровые центры",
      "parent": "entertainment",
      "osm": {
        "leisure": [
          "indoor_play"
        ]
      },
      "terms": [
        "детский игровой центр"
      ],
      "color": "#3973a8",
      "financial_model": true
    },
    {
      "id": "accommodation",
      "label": "Размещение",
      "parent": null,
      "color": "#a83953",
      "financial_model": true
    },
    {
      "id": "hotel",
      "label": "Гостиницы",
      "parent": "accommodation",
      "osm": {
        "tourism": [
          "hotel",
          "motel",
          "guest_house"
        ]
      },
      "taxonomy": [
        "hotel"
      ],
      "terms": [
        "гостиница",
        "отель"
      ],
      "color": "#39a840",
      "financial_model": true
    },
    {
      "id": "hostel",
      "label": "Хостелы",
      "parent": "accommodation",
      "osm": {
        "tourism": [
          "hostel"
        ]
      },
      "taxonomy": [
        "hostel"
      ],
      "terms": [
        "хостел"
      ],
      "color": "#6039a8",
      "financial_model": true
    },
    {
      "id": "office",
      "label": "Услуги для бизнеса и офисы",
      "parent": null,
      "color": "#a88139",
      "financial_model": true
    },
    {
      "id": "business_center",
      "label": "Бизнес-центры и коворкинги",
      "parent": "office",
      "osm": {
        "office": [
          "coworking"
        ]
      },
      "taxonomy": [
        "business_center",
        "coworking_space"
      ],
      "terms": [
        "бизнес-центр",
        "коворкинг"
      ],
      "color": "#39a8a1",
      "financial_model": true
    },
    {
      "id": "bank",
      "label": "Банки",
      "parent": "office",
      "osm": {
        "amenity": [
          "bank"
        ]
      },
      "taxonomy": [
        "bank"
      ],
      "terms": [
        "банк"
      ],
      "color": "#a8398f",
      "financial_model": true
    },
    {
      "id": "real_estate",
      "label": "Агентства недвижимости",
      "parent": "office",
      "osm": {
        "office": [
          "estate_agent"
        ]
      },
      "taxonomy": [
        "real_estate_agent"
      ],
      "terms": [
        "агентство недвижимости"
      ],
      "color": "#6fa839",
      "financial_model": true
    },
    {
      "id": "legal",
      "label": "Юридические услуги и нотариусы",
      "parent": "office",
      "osm": {
        "office": [
          "lawyer",
          "notary"
        ]
      },
      "taxonomy": [
        "lawyer",
        "notary"
      ],
      "terms": [
        "юридические услуги",
        "нотариус"
      ],
      "color": "#394ea8",
      "financial_model": true
    },
    {
      "id": "accounting",
      "label": "Бухгалтерские услуги",
      "parent": "office",
      "osm": {
        "office": [
          "accountant"
        ]
      },
      "taxonomy": [
        "accountant"
      ],
      "terms": [
        "бухгалтерские услуги"
      ],
      "color": "#a84539",
      "financial_model": true
    },
    {
      "id": "transport",
      "label": "Транспорт",
      "parent": null,
      "color": "#39a865",
      "financial_model": true
    },
    {
      "id": "bus_station",
      "label": "Автостанции",
      "parent": "transport",
      "osm": {
        "amenity": [
          "bus_station"
        ]
      },
      "taxonomy": [
        "bus_station"
      ],
      "terms": [
        "автовокзал",
        "автостанция"
      ],
      "color": "#8539a8",
      "financial_model": true
    },
    {
      "id": "railway_station",
      "label": "Железнодорожные станции",
      "parent": "transport",
      "osm": {
        "railway": [
          "station"
        ]
      },
      "taxonomy": [
        "train_station"
      ],
      "terms": [
        "железнодорожная станция"
      ],
      "color": "#a8a639",
      "financial_model": true
    },
    {
      "id": "taxi",
      "label": "Такси",
      "parent": "transport",
      "osm": {
        "amenity": [
          "taxi"
        ]
      },
      "taxonomy": [
        "taxi_service"
      ],
      "terms": [
        "служба такси"
      ],
      "color": "#398aa8",
      "financial_model": true
    }
  ]
} as const
