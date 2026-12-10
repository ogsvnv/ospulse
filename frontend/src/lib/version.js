const CALVER = /^(\\d{2})\\.(0[1-9]|1[0-2])\\.(0[1-9]|[12]\\d|3[01])\\.([1-9]\\d*)$/;
const SEMVER = /^(?:0|[1-9]\\d*)\\.(?:0|[1-9]\\d*)\\.(?:0|[1-9]\\d*)(?:-(?:0|[1-9]\\d*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)(?:\\.(?:0|[1-9]\\d*|[0-9]*[A-Za-z-][0-9A-Za-z-]*))*)?(?:\\+[0-9A-Za-z-]+(?:\\.[0-9A-Za-z-]+)*)?$/;

export function isValidVersion(value) {
    if (typeof value !== 'string' || value.length > 64) return false;
    const match = CALVER.exec(value);
    if (match) {
        const date = new Date(Date.UTC(2000 + Number(match[1]), Number(match[2]) - 1, Number(match[3])));
        return date.getUTCFullYear() === 2000 + Number(match[1])
            && date.getUTCMonth() === Number(match[2]) - 1
            && date.getUTCDate() === Number(match[3]);
    }
    return SEMVER.test(value);
}

// Missing or malformed metadata must not create a misleading mismatch alert.
export function versionsMismatch(frontend, backend) {
    return isValidVersion(frontend) && isValidVersion(backend) && frontend !== backend;
}
