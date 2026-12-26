// --- FILE: frontend/src/config/champions.ts ---
// Historical bots and chess legends: only data here (years, rating, images). Names, titles and mottos
// are read from the message catalogs at access time (getters), so on a language change they update without
// a page reload.

import philidorAvatar from '../assets/champions/philidor.jpg';
import labourdonnaisAvatar from '../assets/champions/labourdonnais.jpg';
import stauntonAvatar from '../assets/champions/staunton.jpg';
import anderssenAvatar from '../assets/champions/anderssen.jpg';
import morphyAvatar from '../assets/champions/morphy.jpg';
import paulsenAvatar from '../assets/champions/paulsen.jpg';
import zukertortAvatar from '../assets/champions/zukertort.jpg';
import steinitzAvatar from '../assets/champions/Steinitz.jpg';
import chigorinAvatar from '../assets/champions/Chigorin.jpg';
import tarraschAvatar from '../assets/champions/Tarrasch.jpg';
import pillsburyAvatar from '../assets/champions/Pillsbury.jpg';
import marshallAvatar from '../assets/champions/Marshall.jpg';
import nimzowitschAvatar from '../assets/champions/Nimzowitsch.jpg';
import retiAvatar from '../assets/champions/Reti.jpg';
import tartakowerAvatar from '../assets/champions/Tartakower.jpg';
import botvinnikAvatar from '../assets/champions/Botvinnik.jpg';
import talAvatar from '../assets/champions/Tal.jpg';
import petrosianAvatar from '../assets/champions/Petrosian.jpg';
import laskerAvatar from '../assets/champions/Lasker.jpg';
import rubinsteinAvatar from '../assets/champions/Rubinstein.jpg';
import capablancaAvatar from '../assets/champions/Capablanca.jpg';
import alekhineAvatar from '../assets/champions/Alekhine.jpg';
import {t} from '../i18n';

export type HistoricalBotId =
    | 'philidor'
    | 'labourdonnais'
    | 'staunton'
    | 'anderssen'
    | 'morphy'
    | 'paulsen'
    | 'zukertort'
    // Second-wave masters (task 21.5): portraits come from the champions section.
    | 'steinitz'
    | 'lasker'
    | 'rubinstein'
    | 'capablanca'
    | 'alekhine'
    | 'chigorin' | 'tarrasch' | 'pillsbury' | 'marshall' | 'nimzowitsch' | 'reti' | 'tartakower'
    | 'botvinnik' | 'tal' | 'petrosian';

/** Historical bot or workshop opponent (a persona with sliders). */
export type BotOpponentId = HistoricalBotId | 'custom';

export interface HistoricalBotProfile {
    id: BotOpponentId;
    name: string;
    shortName: string;
    playerLabel: string;
    title: string;
    era: string;
    rating: number;
    motto: string;
    avatar: string;
    fallbackAvatar: string;
}

function historicalBot(id: HistoricalBotId, era: string, rating: number, avatar: string, fallback = `/assets/champions/${id}.jpg`): HistoricalBotProfile {
    return {
        id,
        era,
        rating,
        avatar,
        fallbackAvatar: fallback,
        get name() {
            return t(`bots.profiles.${id}.name`);
        },
        get shortName() {
            return t(`bots.profiles.${id}.shortName`);
        },
        get playerLabel() {
            return t(`bots.profiles.${id}.playerLabel`);
        },
        get title() {
            return t(`bots.profiles.${id}.title`);
        },
        get motto() {
            return t(`bots.profiles.${id}.motto`);
        },
    };
}

export const HISTORICAL_BOTS: Record<HistoricalBotId, HistoricalBotProfile> = {
    philidor: historicalBot('philidor', '1749–1795', 1850, philidorAvatar),
    labourdonnais: historicalBot('labourdonnais', '1795–1840', 1950, labourdonnaisAvatar),
    staunton: historicalBot('staunton', '1810–1874', 2000, stauntonAvatar),
    anderssen: historicalBot('anderssen', '1818–1879', 2100, anderssenAvatar),
    morphy: historicalBot('morphy', '1837–1884', 2150, morphyAvatar),
    paulsen: historicalBot('paulsen', '1833–1891', 2080, paulsenAvatar),
    zukertort: historicalBot('zukertort', '1842–1888', 2120, zukertortAvatar),
    steinitz: historicalBot('steinitz', '1836–1900', 2050, steinitzAvatar, '/assets/champions/Steinitz.jpg'),
    lasker: historicalBot('lasker', '1868–1941', 2250, laskerAvatar, '/assets/champions/Lasker.jpg'),
    rubinstein: historicalBot('rubinstein', '1880–1961', 2200, rubinsteinAvatar, '/assets/champions/Rubinstein.jpg'),
    capablanca: historicalBot('capablanca', '1888–1942', 2300, capablancaAvatar, '/assets/champions/Capablanca.jpg'),
    alekhine: historicalBot('alekhine', '1892–1946', 2300, alekhineAvatar, '/assets/champions/Alekhine.jpg'),
    chigorin: historicalBot('chigorin', '1850–1908', 2150, chigorinAvatar, '/assets/champions/Chigorin.jpg'),
    tarrasch: historicalBot('tarrasch', '1862–1934', 2200, tarraschAvatar, '/assets/champions/Tarrasch.jpg'),
    pillsbury: historicalBot('pillsbury', '1872–1906', 2250, pillsburyAvatar, '/assets/champions/Pillsbury.jpg'),
    marshall: historicalBot('marshall', '1877–1944', 2200, marshallAvatar, '/assets/champions/Marshall.jpg'),
    nimzowitsch: historicalBot('nimzowitsch', '1886–1935', 2250, nimzowitschAvatar, '/assets/champions/Nimzowitsch.jpg'),
    reti: historicalBot('reti', '1889–1929', 2200, retiAvatar, '/assets/champions/Reti.jpg'),
    tartakower: historicalBot('tartakower', '1887–1956', 2150, tartakowerAvatar, '/assets/champions/Tartakower.jpg'),
    botvinnik: historicalBot('botvinnik', '1911–1995', 2400, botvinnikAvatar, '/assets/champions/Botvinnik.jpg'),
    tal: historicalBot('tal', '1936–1992', 2450, talAvatar, '/assets/champions/Tal.jpg'),
    petrosian: historicalBot('petrosian', '1929–1984', 2400, petrosianAvatar, '/assets/champions/Petrosian.jpg'),
};

export const HISTORICAL_BOTS_LIST: (HistoricalBotProfile & {id: HistoricalBotId})[] =
    Object.values(HISTORICAL_BOTS) as (HistoricalBotProfile & {id: HistoricalBotId})[];

export type ChampionId =
    | 'Steinitz' | 'Lasker' | 'Rubinstein' | 'Marshall' | 'Tarrasch' | 'Schlechter' | 'Capablanca' | 'Alekhine'
    | 'Bogoljubow' | 'Euwe' | 'Keres' | 'Botvinnik' | 'Geller' | 'Bronstein' | 'Korchnoi' | 'Smyslov' | 'Tal'
    | 'Petrosian' | 'Spassky' | 'Fischer' | 'Karpov' | 'Kasparov' | 'Short' | 'Timman' | 'Kamsky' | 'Kramnik'
    | 'Ivanchuk' | 'Ponomariov' | 'Leko' | 'Kasimdzhanov' | 'Topalov' | 'Anand' | 'Gelfand' | 'Carlsen' | 'Caruana'
    | 'Ding' | 'Gukesh' | 'Sindarov';

/**
 * What a card says under the name (task 48.38, owner decision 26.12.2026):
 * world - the undisputed world champion, years of holding the title;
 * fide - a FIDE world champion of the split title (1993-2006), years of holding it;
 * challenger - played a match (or the FIDE final) for the world title, the years of those matches;
 * career - a great player who never played for the title (Rubinstein, Keres, Geller, Korchnoi), years of activity.
 */
export type ChampionTitle = 'world' | 'fide' | 'challenger' | 'career';

export interface ChampionProfile {
    id: ChampionId;
    title: ChampionTitle;
    /** The first year shown; the list is ordered by it. */
    from: number;
    img: string;
    readonly name: string;
    readonly years: string;
}

function profile(id: ChampionId, title: ChampionTitle, from: number, years: () => string): ChampionProfile {
    return {
        id,
        title,
        from,
        img: `/assets/champions/${id}.jpg`,
        get name() {
            return t(`champions.names.${id}`);
        },
        get years() {
            return years();
        },
    };
}

/** A span of years: a title held or a career; to = null - to this day. */
function span(id: ChampionId, title: Exclude<ChampionTitle, 'challenger'>, from: number, to: number | null): ChampionProfile {
    return profile(id, title, from, () => `${from}–${to ?? t('champions.present')}`);
}

/** A challenger: the years of the title matches played. */
function challenger(id: ChampionId, matchYears: number[]): ChampionProfile {
    return profile(id, 'challenger', matchYears[0], () => matchYears.join(', '));
}

/** In the order of the first year shown, so the page reads as the history of the title. */
export const CHAMPIONS_LIST: ChampionProfile[] = [
    span('Steinitz', 'world', 1886, 1894),
    span('Lasker', 'world', 1894, 1921),
    span('Rubinstein', 'career', 1901, 1932),
    challenger('Marshall', [1907]),
    challenger('Tarrasch', [1908]),
    challenger('Schlechter', [1910]),
    span('Capablanca', 'world', 1921, 1927),
    span('Alekhine', 'world', 1927, 1946),
    challenger('Bogoljubow', [1929, 1934]),
    span('Euwe', 'world', 1935, 1937),
    span('Keres', 'career', 1935, 1975),
    span('Botvinnik', 'world', 1948, 1963),
    span('Geller', 'career', 1949, 1998),
    challenger('Bronstein', [1951]),
    span('Korchnoi', 'career', 1952, 2015),
    span('Smyslov', 'world', 1957, 1958),
    span('Tal', 'world', 1960, 1961),
    span('Petrosian', 'world', 1963, 1969),
    span('Spassky', 'world', 1969, 1972),
    span('Fischer', 'world', 1972, 1975),
    span('Karpov', 'world', 1975, 1985),
    span('Kasparov', 'world', 1985, 2000),
    challenger('Short', [1993]),
    challenger('Timman', [1993]),
    challenger('Kamsky', [1996]),
    span('Kramnik', 'world', 2000, 2007),
    challenger('Ivanchuk', [2002]),
    span('Ponomariov', 'fide', 2002, 2004),
    challenger('Leko', [2004]),
    span('Kasimdzhanov', 'fide', 2004, 2005),
    span('Topalov', 'fide', 2005, 2006),
    span('Anand', 'world', 2007, 2013),
    challenger('Gelfand', [2012]),
    span('Carlsen', 'world', 2013, 2023),
    challenger('Caruana', [2018]),
    span('Ding', 'world', 2023, 2024),
    span('Gukesh', 'world', 2024, 2026),
    span('Sindarov', 'world', 2026, null),
];
