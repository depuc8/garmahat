// Pure helpers for the volunteer web view's own-record resolvers (me, setDuty, updatePosition).
//
// Concatenated after dash-map.js into the APPSYNC_JS code (`export` stripped), and unit-tested
// with vitest. Same subset rules as dash-map.js: no classic for loops, while, try/catch, Date.
// Pass volunteerOf(item, env) from dash-map.js to selfView.

const GEOHASH_ALPHABET = '0123456789bcdefghjkmnpqrstuvwxyz';
const STEPS = [
  0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17,
  18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34,
];

// Precision-7 geohash (about 150 m), the same value tools/seed/patna.py stores next to a position.
// 35 bits alternate longitude, latitude and every fifth bit completes one base-32 character.
export function geohash7(lat, lng) {
  let latLo = -90;
  let latHi = 90;
  let lngLo = -180;
  let lngHi = 180;
  let index = 0;
  let out = '';
  for (const step of STEPS) {
    if (step % 2 === 0) {
      const mid = (lngLo + lngHi) / 2;
      if (lng >= mid) { index = index * 2 + 1; lngLo = mid; } else { index = index * 2; lngHi = mid; }
    } else {
      const mid = (latLo + latHi) / 2;
      if (lat >= mid) { index = index * 2 + 1; latLo = mid; } else { index = index * 2; latHi = mid; }
    }
    if (step % 5 === 4) {
      out += GEOHASH_ALPHABET.substring(index, index + 1);
      index = 0;
    }
  }
  return out;
}

export function validPoint(p) {
  return !!p && typeof p.lat === 'number' && typeof p.lng === 'number'
    && p.lat >= -90 && p.lat <= 90 && p.lng >= -180 && p.lng <= 180;
}

// The bag becomes a map item -> quantity. Null means the input is invalid.
export function bagMap(bag) {
  const out = {};
  for (const entry of bag) {
    if (typeof entry.item !== 'string' || entry.item === '' || entry.quantity < 0 || entry.quantity > 1000) return null;
    out[entry.item] = entry.quantity;
  }
  return out;
}

export function selfView(volunteer) {
  // activeCase, pendingOffers and activePickup arrive with the claim transactions (T11).
  return { volunteer, activeCase: null, pendingOffers: [], activePickup: null };
}

// SET parts shared by setDuty and updatePosition when a position is present.
function positionParts(point, source, accuracyM, nowIso, names, values) {
  names['#lastPos'] = 'lastPos'; names['#lastPosAt'] = 'lastPosAt';
  names['#positionSource'] = 'positionSource'; names['#geohash'] = 'geohash';
  values[':lastPos'] = { lat: point.lat, lng: point.lng };
  values[':lastPosAt'] = nowIso;
  values[':positionSource'] = source;
  values[':geohash'] = geohash7(point.lat, point.lng);
  let set = ', #lastPos = :lastPos, #lastPosAt = :lastPosAt, #positionSource = :positionSource, #geohash = :geohash';
  if (typeof accuracyM === 'number') {
    names['#accuracy'] = 'lastPosAccuracyM';
    values[':accuracy'] = accuracyM;
    set += ', #accuracy = :accuracy';
  }
  return set;
}

const existsCondition = () => ({ expression: 'attribute_exists(#pk)', expressionNames: { '#pk': 'PK' } });
const activeCondition = () => ({
  expression: 'attribute_exists(#pk) AND #active = :true',
  expressionNames: { '#pk': 'PK', '#active': 'active' },
  expressionValues: { ':true': true },
});

// UpdateItem pieces for setDuty on the caller's own VOL#<id>/META item.
export function dutyUpdate(args, vol, volunteerId, nowIso) {
  const names = { '#onDuty': 'onDuty' };
  const values = { ':on': args.onDuty, ':one': 1 };
  let set = '#onDuty = :on';
  let remove = '';
  // GSI2 lists on-duty volunteers: ONDUTY#<city> / <zone>#<id>.
  if (args.onDuty) {
    names['#gpk'] = 'GSI2PK'; names['#gsk'] = 'GSI2SK';
    values[':gpk'] = 'ONDUTY#' + vol.cityId;
    values[':gsk'] = (vol.zones && vol.zones.length > 0 ? vol.zones[0] : 'none') + '#' + volunteerId;
    set += ', #gpk = :gpk, #gsk = :gsk';
  } else {
    names['#gpk'] = 'GSI2PK'; names['#gsk'] = 'GSI2SK';
    remove = ' REMOVE #gpk, #gsk';
  }
  if (args.travelMode) { names['#travelMode'] = 'travelMode'; values[':travelMode'] = args.travelMode; set += ', #travelMode = :travelMode'; }
  if (args.bag) { names['#bag'] = 'bag'; values[':bag'] = bagMap(args.bag); set += ', #bag = :bag'; }
  // The web view has no source argument; a position sent with setDuty is a pin the volunteer placed.
  if (args.position) set += positionParts(args.position, 'map_pin', null, nowIso, names, values);
  return {
    expression: 'SET ' + set + remove + ' ADD #version :one',
    names: { ...names, '#version': 'version' },
    values,
    // A volunteer that coordinators have deactivated cannot go on duty.
    condition: args.onDuty ? activeCondition() : existsCondition(),
  };
}

export function positionUpdate(args, nowIso) {
  const names = {};
  const values = { ':one': 1 };
  const set = positionParts(args.position, args.source.toLowerCase(), args.accuracyM, nowIso, names, values).slice(2);
  let remove = '';
  if (typeof args.accuracyM !== 'number') { names['#accuracy'] = 'lastPosAccuracyM'; remove = ' REMOVE #accuracy'; }
  return {
    expression: 'SET ' + set + remove + ' ADD #version :one',
    names: { ...names, '#version': 'version' },
    values,
    condition: activeCondition(),
  };
}
