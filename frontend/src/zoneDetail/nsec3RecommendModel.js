// NSEC3 nach RFC 9276 (3.0.1, WS301-D): Hinweis `nsec3_legacy_params` aus dem DNSSEC-Status (Backend
// dnssec_logic.build_hints) und der Body fuer das Umstellen per PUT …/nsec3 (api.updateNsec3). Rein, ohne React/i18n
// (node --test: frontend/tests/soaRepair.test.mjs).
//
// Der Key liegt im bestehenden Hinweis-Namensraum dnssec.hint.*; HINT_KEYS in dnssecModel.js bleibt unveraendert
// (DnssecHints.jsx bildet den neuen Code selbst ab).

export const NSEC3_LEGACY_HINT = 'nsec3_legacy_params'
export const NSEC3_LEGACY_HINT_KEY = 'dnssec.hint.nsec3LegacyParams'
export const NSEC3_LEGACY_APPLY_KEY = 'dnssec.hint.nsec3LegacyParamsApply'
export const NSEC3_RECOMMENDED_ITERATIONS = 0
export const NSEC3_RECOMMENDED_SALT = '-'

export function isNsec3LegacyHint(hint) {
    return hint?.code === NSEC3_LEGACY_HINT
}

/**
 * Body fuer PUT /dnssec/{server}/{zone}/nsec3: 0 Iterationen, kein Salt; Opt-out und Narrow bleiben wie im Status
 * (status.nsec.opt_out/narrow). bump_serial fehlt bewusst = Backend-Standard (Master/Producer: Serial + NOTIFY).
 */
export function recommendedNsec3Body(nsec) {
    return {
        nsec_mode: 'nsec3',
        nsec3_iterations: NSEC3_RECOMMENDED_ITERATIONS,
        nsec3_salt: NSEC3_RECOMMENDED_SALT,
        nsec3_optout: !!nsec?.opt_out,
        nsec3narrow: !!nsec?.narrow,
    }
}

/** Parameterstring wie PowerDNS ihn zeigt, z. B. "1 0 0 -" bzw. "1 1 0 -" bei Opt-out. */
export function recommendedNsec3Param(nsec) {
    return `1 ${nsec?.opt_out ? 1 : 0} ${NSEC3_RECOMMENDED_ITERATIONS} ${NSEC3_RECOMMENDED_SALT}`
}

/** Text des Hinweises; Platzhalter aus hint.params (Fallback: Werte aus dem Status). */
export function nsec3LegacyHintText(hint, t, nsec) {
    const p = hint?.params || {}
    return t(NSEC3_LEGACY_HINT_KEY, {
        nsec3param: p.nsec3param || nsec?.nsec3param || '—',
        recommended: p.recommended || recommendedNsec3Param(nsec),
    })
}
