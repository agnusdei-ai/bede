/** Which license a key names. A renewal gives a license a new key
 * (src/license/renew.ts), and every earlier key still names it. Use as
 * `where l.id = ${LICENSE_FOR_KEY}` and bind the key twice. */
export const LICENSE_FOR_KEY = `(select id from licenses where license_key=?
  union all select license_id from license_keys where license_key=? limit 1)`;
