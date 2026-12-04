# JOB / IMDb database: schema and statistics (PostgreSQL 16)

21 tables, 74.3M rows, 5.1 GB of table data. Read-only analytical workload.
Existing indexes: primary keys on every `id` column only (no secondary index).
No foreign key is declared; `-> table.id` marks the column each join key refers to.
`distinct` is the exact number of distinct values; `pg_stats est.` is the
PostgreSQL planner estimate from sampling, which the optimizer actually uses and
which can be far off. `null` is the exact share of NULLs.
`corr` is the correlation between column order and physical row order, `top` the most
common values with their frequency (planner statistics). Small dimension tables are
listed with their full content.
`max` is the longest value of a text column. A B-tree index entry cannot exceed
2704 bytes: CREATE INDEX fails on a column marked `NOT INDEXABLE`,
alone or with other columns.

## cast_info (36 279 716 rows, 1.9 GB)
  - id integer NOT NULL PRIMARY KEY
  - person_id integer NOT NULL -> name.id | distinct=4.1M (pg_stats est. 71.6k) | corr=0.70
  - movie_id integer NOT NULL -> title.id | distinct=2.3M (pg_stats est. 1.1M) | corr=0.00
  - person_role_id integer -> char_name.id | distinct=3.1M (pg_stats est. 22.5k) | null=52% | corr=0.43 | top: '1' 3.6%, '4463' 1.8%
  - note text | max 922 B | distinct=715.6k (pg_stats est. 3.7k) | null=61% | corr=0.05 | top: '(producer)' 3.7%, '(executive producer)' 2.5%, '(writer)' 2.0%, '(voice)' 1.9%, '(uncredited)' 1.7%
  - nr_order integer | distinct=1.1k (pg_stats est. 140) | null=70% | corr=0.02 | top: '1' 3.7%, '2' 2.6%, '3' 2.2%, '4' 2.0%, '5' 1.8%
  - role_id integer NOT NULL -> role_type.id | distinct=11 (pg_stats est. 11) | corr=1.00 | top: '1'=actor 35.0%, '2'=actress 20.9%, '10'=miscellaneous crew 11.6%, '3'=producer 10.7%, '4'=writer 7.6%

## movie_info (14 891 951 rows, 1.2 GB)
  - id integer NOT NULL PRIMARY KEY
  - movie_id integer NOT NULL -> title.id | distinct=2.5M (pg_stats est. 371.5k) | corr=0.12
  - info_type_id integer NOT NULL -> info_type.id | distinct=71 (pg_stats est. 70) | corr=-0.13 | top: '16'=release dates 20.1%, '3'=genres 11.0%, '7'=tech info 9.5%, '2'=color info 8.9%, '4'=languages 8.9%
  - info text NOT NULL | max 19 kB | NOT INDEXABLE: 225 values exceed the B-tree entry limit | distinct=2.7M (pg_stats est. 20.0k) | corr=-0.09 | top: 'Color' 7.1%, 'English' 5.4%, 'USA' 3.6%, 'Short' 2.5%, 'Black and White' 1.9%
  - note text | max 387 B | distinct=133.6k (pg_stats est. 2.0k) | null=90% | corr=-0.07

## movie_keyword (4 523 930 rows, 191 MB)
  - id integer NOT NULL PRIMARY KEY
  - movie_id integer NOT NULL -> title.id | distinct=476.8k (pg_stats est. 98.6k) | corr=1.00
  - keyword_id integer NOT NULL -> keyword.id | distinct=134.2k (pg_stats est. 15.0k) | corr=0.01 | top: '335' 1.5%, '16264' 1.2%

## name (4 167 508 rows, 435 MB)
  - id integer NOT NULL PRIMARY KEY
  - name text NOT NULL | max 106 B | distinct=3.6M (pg_stats est. 1.8M) | corr=0.26
  - imdb_index character varying(12) | max 9 B | distinct=179 (pg_stats est. 81) | null=79% | corr=0.15 | top: 'I' 6.2%, 'II' 5.6%, 'III' 2.5%, 'IV' 1.4%, 'V' 1.1%
  - imdb_id integer | distinct=0 (pg_stats est. 0) | null=100%
  - gender character varying(1) | max 1 B | distinct=2 (pg_stats est. 2) | null=35% | corr=-0.38 | top: 'm' 42.0%, 'f' 23.2%
  - name_pcode_cf character varying(5) | max 5 B | distinct=23.6k (pg_stats est. 12.5k) | corr=0.26
  - name_pcode_nf character varying(5) | max 5 B | distinct=23.3k (pg_stats est. 10.9k) | null=2% | corr=0.03
  - surname_pcode character varying(5) | max 4 B | distinct=4.7k (pg_stats est. 2.7k) | null=22% | corr=0.25
  - md5sum character varying(32) | max 32 B | distinct=4.2M (pg_stats est. 4.2M) | corr=-0.00

## char_name (3 140 350 rows, 285 MB)
  - id integer NOT NULL PRIMARY KEY
  - name text NOT NULL | max 478 B | distinct=3.1M (pg_stats est. 3.1M) | corr=0.02
  - imdb_index character varying(12) | max 2 B | distinct=6 (pg_stats est. 0) | null=100%
  - imdb_id integer | distinct=0 (pg_stats est. 0) | null=100%
  - name_pcode_nf character varying(5) | max 5 B | distinct=23.1k (pg_stats est. 12.4k) | corr=0.02 | top: 'H5241' 2.5%, 'H6241' 1.0%
  - surname_pcode character varying(5) | max 5 B | distinct=17.2k (pg_stats est. 5.0k) | null=15% | corr=0.04
  - md5sum character varying(32) | max 32 B | distinct=3.1M (pg_stats est. 3.1M) | corr=0.01

## person_info (2 969 153 rows, 399 MB)
  - id integer NOT NULL PRIMARY KEY
  - person_id integer NOT NULL -> name.id | distinct=550.7k (pg_stats est. 121.0k) | corr=0.40
  - info_type_id integer NOT NULL -> info_type.id | distinct=22 (pg_stats est. 22) | corr=0.10 | top: '17'=trivia 21.1%, '25'=other works 13.9%, '21'=birth date 11.9%, '20'=birth notes 11.3%, '26'=birth name 4.7%
  - info text NOT NULL | max 54 kB | NOT INDEXABLE: 3812 values exceed the B-tree entry limit | distinct=1.9M (pg_stats est. 151.4k) | corr=0.03
  - note text | max 430 B | distinct=50.0k (pg_stats est. 2.2k) | null=97% | corr=0.02

## movie_companies (2 609 129 rows, 147 MB)
  - id integer NOT NULL PRIMARY KEY
  - movie_id integer NOT NULL -> title.id | distinct=1.1M (pg_stats est. 488.5k) | corr=0.46
  - company_id integer NOT NULL -> company_name.id | distinct=235.0k (pg_stats est. 19.9k) | corr=0.59 | top: '6' 2.4%, '19' 2.0%, '160' 1.4%, '27' 1.0%
  - company_type_id integer NOT NULL -> company_type.id | distinct=2 (pg_stats est. 2) | corr=1.00 | top: '2'=production companies 51.1%, '1'=distributors 48.9%
  - note text | max 208 B | distinct=66.5k (pg_stats est. 5.9k) | null=49% | corr=0.20

## title (2 528 386 rows, 281 MB)
  - id integer NOT NULL PRIMARY KEY
  - title text NOT NULL | max 334 B | distinct=1.5M (pg_stats est. 146.3k) | corr=0.40
  - imdb_index character varying(12) | max 5 B | distinct=24 (pg_stats est. 7) | null=99% | corr=0.38
  - kind_id integer NOT NULL -> kind_type.id | distinct=6 (pg_stats est. 6) | corr=-0.39 | top: '7'=episode 61.1%, '1'=movie 25.7%, '4'=video movie 4.7%, '3'=tv movie 4.1%, '2'=tv series 3.8%
  - production_year integer | distinct=132 (pg_stats est. 123) | null=3% | corr=-0.16 | top: '2012' 6.5%, '2011' 6.2%, '2010' 5.5%, '2009' 5.0%, '2007' 4.8%
  - imdb_id integer | distinct=0 (pg_stats est. 0) | null=100%
  - phonetic_code character varying(5) | max 5 B | distinct=23.3k (pg_stats est. 11.5k) | null=28% | corr=0.21
  - episode_of_id integer -> title.id | distinct=51.5k (pg_stats est. 14.6k) | null=39% | corr=0.99
  - season_nr integer | distinct=96 (pg_stats est. 61) | null=56% | corr=0.35 | top: '1' 23.8%, '2' 6.2%, '3' 3.6%, '4' 2.4%, '5' 1.6%
  - episode_nr integer | distinct=14.9k (pg_stats est. 1.2k) | null=56% | corr=0.05 | top: '1' 2.9%, '2' 2.5%, '4' 2.5%, '3' 2.4%, '6' 2.1%
  - series_years character varying(49) | max 9 B | distinct=1.4k (pg_stats est. 244) | null=96% | corr=0.00
  - md5sum character varying(32) | max 32 B | distinct=2.5M (pg_stats est. 2.5M) | corr=0.00

## movie_info_idx (1 380 035 rows, 62 MB)
  - id integer NOT NULL PRIMARY KEY
  - movie_id integer NOT NULL -> title.id | distinct=459.9k (pg_stats est. 484.8k) | corr=1.00
  - info_type_id integer NOT NULL -> info_type.id | distinct=5 (pg_stats est. 4) | corr=0.33 | top: '100'=votes 33.4%, '99'=votes distribution 33.4%, '101'=rating 33.3%
  - info text NOT NULL | max 10 B | distinct=146.2k (pg_stats est. 11.0k) | corr=-0.05 | top: '6' 2.0%, '5' 1.9%, '7' 1.7%, '8' 1.5%, '9' 1.4%
  - note text | distinct=0 (pg_stats est. 0) | null=100%

## aka_name (901 343 rows, 89 MB)
  - id integer NOT NULL PRIMARY KEY
  - person_id integer NOT NULL -> name.id | distinct=588.2k (pg_stats est. 372.1k) | corr=0.03
  - name text NOT NULL | max 218 B | distinct=810.6k (pg_stats est. 494.8k) | corr=0.48
  - imdb_index character varying(12) | max 3 B | distinct=5 (pg_stats est. 0) | null=100%
  - name_pcode_cf character varying(5) | max 5 B | distinct=22.0k (pg_stats est. 12.3k) | corr=0.48
  - name_pcode_nf character varying(5) | max 5 B | distinct=21.1k (pg_stats est. 10.5k) | null=12% | corr=0.02
  - surname_pcode character varying(5) | max 4 B | distinct=4.3k (pg_stats est. 2.6k) | null=31% | corr=0.55
  - md5sum character varying(32) | max 32 B | distinct=810.6k (pg_stats est. 494.8k) | corr=0.01

## aka_title (361 472 rows, 49 MB)
  - id integer NOT NULL PRIMARY KEY
  - movie_id integer NOT NULL -> title.id | distinct=205.6k (pg_stats est. 140.3k) | corr=0.87
  - title text NOT NULL | max 564 B | distinct=313.6k (pg_stats est. 258.9k) | corr=0.12
  - imdb_index character varying(12) | max 4 B | distinct=12 (pg_stats est. 7) | null=99% | corr=0.58
  - kind_id integer NOT NULL -> kind_type.id | distinct=6 (pg_stats est. 6) | corr=0.49 | top: '1'=movie 81.1%, '3'=tv movie 7.5%, '2'=tv series 5.6%, '4'=video movie 3.9%, '6'=video game 1.2%
  - production_year integer | distinct=128 (pg_stats est. 124) | null=1% | corr=-0.09 | top: '2008' 2.4%, '2009' 2.4%, '2010' 2.2%, '2006' 2.1%, '2007' 2.0%
  - phonetic_code character varying(5) | max 5 B | distinct=20.0k (pg_stats est. 12.2k) | null=1% | corr=0.15
  - episode_of_id integer -> title.id | distinct=754 (pg_stats est. 240) | null=99% | corr=0.05
  - season_nr integer | distinct=40 (pg_stats est. 18) | null=99% | corr=0.43
  - episode_nr integer | distinct=162 (pg_stats est. 54) | null=99% | corr=0.06
  - note text | max 72 B | distinct=3.4k (pg_stats est. 1.3k) | null=8% | corr=0.07 | top: '(Italy)' 11.3%, '(International: English title)' 8.8%, '(West Germany)' 7.1%, '(Germany)' 6.6%, '(USA)' 4.5%
  - md5sum character varying(32) | max 32 B | distinct=346.3k (pg_stats est. 333.2k) | corr=0.00

## company_name (234 997 rows, 24 MB)
  - id integer NOT NULL PRIMARY KEY
  - name text NOT NULL | max 176 B | distinct=224.4k (pg_stats est. 208.3k) | corr=-0.00
  - country_code character varying(255) | max 6 B | distinct=215 (pg_stats est. 162) | null=10% | corr=0.21 | top: '[us]' 36.3%, '[gb]' 6.8%, '[fr]' 4.3%, '[ca]' 4.1%, '[de]' 4.1%
  - imdb_id integer | distinct=0 (pg_stats est. 0) | null=100%
  - name_pcode_nf character varying(5) | max 5 B | distinct=18.5k (pg_stats est. 11.3k) | corr=-0.00
  - name_pcode_sf character varying(5) | max 5 B | distinct=17.4k (pg_stats est. 10.5k) | null=10% | corr=-0.00
  - md5sum character varying(32) | max 32 B | distinct=235.0k (pg_stats est. 235.0k) | corr=0.00

## complete_cast (135 086 rows, 6 MB)
  - id integer NOT NULL PRIMARY KEY
  - movie_id integer -> title.id | distinct=93.5k (pg_stats est. 84.5k) | corr=0.23
  - subject_id integer NOT NULL -> comp_cast_type.id | distinct=2 (pg_stats est. 2) | corr=1.00 | top: '1'=cast 63.4%, '2'=crew 36.6%
  - status_id integer NOT NULL -> comp_cast_type.id | distinct=2 (pg_stats est. 2) | corr=0.67 | top: '3'=complete 82.0%, '4'=complete+verified 18.0%

## keyword (134 170 rows, 8 MB)
  - id integer NOT NULL PRIMARY KEY
  - keyword text NOT NULL | max 74 B | distinct=134.2k (pg_stats est. 134.2k) | corr=0.03
  - phonetic_code character varying(5) | max 5 B | distinct=15.5k (pg_stats est. 10.5k) | corr=0.03 | top: 'R1652' 5.6%

## movie_link (29 997 rows, 1 MB)
  - id integer NOT NULL PRIMARY KEY
  - movie_id integer NOT NULL -> title.id | distinct=6.4k (pg_stats est. 6.4k) | corr=0.99 | top: '132249' 1.9%, '73710' 1.7%
  - linked_movie_id integer NOT NULL -> title.id | distinct=16.2k (pg_stats est. 16.2k) | corr=-0.03
  - link_type_id integer NOT NULL -> link_type.id | distinct=16 (pg_stats est. 16) | corr=0.16 | top: '5'=references 28.6%, '6'=referenced in 18.3%, '9'=features 17.3%, '13'=version of 11.1%, '10'=featured in 7.4%

## info_type (113 rows, 8 kB)
  - id integer NOT NULL PRIMARY KEY, info: 1='runtimes', 2='color info', 3='genres', 4='languages', 5='certificates', 6='sound mix', 7='tech info', 8='countries', 9='taglines', 10='keywords', 11='alternate versions', 12='crazy credits', 13='goofs', 14='soundtrack', 15='quotes', 16='release dates', 17='trivia', 18='locations', 19='mini biography', 20='birth notes', 21='birth date', 22='height', 23='death date', 24='spouse', 25='other works', 26='birth name', 27='salary history', 28='nick names', 29='books', 30='agent address', 31='biographical movies', 32='portrayed in', 33='where now', 34='trade mark', 35='interviews', 36='article', 37='magazine cover photo', 38='pictorial', 39='death notes', 40='LD disc format', 41='LD year', 42='LD digital sound', 43='LD official retail price', 44='LD frequency response', 45='LD pressing plant', 46='LD length', 47='LD language', 48='LD review', 49='LD spaciality', 50='LD release date', 51='LD production country', 52='LD contrast', 53='LD color rendition', 54='LD picture format', 55='LD video noise', 56='LD video artifacts', 57='LD release country', 58='LD sharpness', 59='LD dynamic range', 60='LD audio noise', 61='LD color information', 62='LD group genre', 63='LD quality program', 64='LD close captions-teletext-ld-g', 65='LD category', 66='LD analog left', 67='LD certification', 68='LD audio quality', 69='LD video quality', 70='LD aspect ratio', 71='LD analog right', 72='LD additional information', 73='LD number of chapter stops', 74='LD dialogue intellegibility', 75='LD disc size', 76='LD master format', 77='LD subtitles', 78='LD status of availablility', 79='LD quality of source', 80='LD number of sides', 81='LD video standard', 82='LD supplement', 83='LD original title', 84='LD sound encoding', 85='LD number', 86='LD label', 87='LD catalog number', 88='LD laserdisc title', 89='screenplay-teleplay', 90='novel', 91='adaption', 92='book', 93='production process protocol', 94='printed media reviews', 95='essays', 96='other literature', 97='mpaa', 98='plot', 99='votes distribution', 100='votes', 101='rating', 102='production dates', 103='copyright holder', 104='filming dates', 105='budget', 106='weekend gross', 107='gross', 108='opening weekend', 109='rentals', 110='admissions', 111='studios', 112='top 250 rank', 113='bottom 10 rank'

## link_type (18 rows, 8 kB)
  - id integer NOT NULL PRIMARY KEY, link: 1='follows', 2='followed by', 3='remake of', 4='remade as', 5='references', 6='referenced in', 7='spoofs', 8='spoofed in', 9='features', 10='featured in', 11='spin off from', 12='spin off', 13='version of', 14='similar to', 15='edited into', 16='edited from', 17='alternate language version of', 18='unknown link'

## role_type (12 rows, 8 kB)
  - id integer NOT NULL PRIMARY KEY, role: 1='actor', 2='actress', 3='producer', 4='writer', 5='cinematographer', 6='composer', 7='costume designer', 8='director', 9='editor', 10='miscellaneous crew', 11='production designer', 12='guest'

## kind_type (7 rows, 8 kB)
  - id integer NOT NULL PRIMARY KEY, kind: 1='movie', 2='tv series', 3='tv movie', 4='video movie', 5='tv mini series', 6='video game', 7='episode'

## comp_cast_type (4 rows, 8 kB)
  - id integer NOT NULL PRIMARY KEY, kind: 1='cast', 2='crew', 3='complete', 4='complete+verified'

## company_type (4 rows, 8 kB)
  - id integer NOT NULL PRIMARY KEY, kind: 1='distributors', 2='production companies', 3='special effects companies', 4='miscellaneous companies'
