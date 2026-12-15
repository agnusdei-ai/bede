# Protecting your Bede

## Make a backup

**Back up Bede** saves everything: your children's records, your settings and
keys, and the certificate your tablets trust.

| Computer | Where the button is |
|---|---|
| Mac | **Back up Bede** in the Bede Installer app |
| Windows | Start menu, **Back up Bede** |
| Linux | App menu, **Back up Bede** |

The first time, Bede shows a **restore code**. Write it on paper and keep it
away from the computer, then type it back so Bede knows your copy is right.
Without it nobody can open your backups, including us. Every three months Bede
asks for it again. If you cannot find it, Bede offers a new code; backups made
before still open only with the old one.

**The restore code is not the Recovery Kit.**

| | Restore code | Recovery Kit |
|---|---|---|
| What it is for | Opening a backup | Signing in again if you are locked out |
| Used with | The backup file | Your Bede PIN |
| Looks like | 8 groups of 4 | 8 groups of 4 (older ones: 6) |

Keep both, apart from the computer. A backup contains everything, so anyone with
the file **and** the code can read it.

Save to a USB drive, then unplug it. Ransomware can destroy a backup that stays
connected to the computer. Do this every week, and before any update.

**What Bede tells you.** The date of the last backup, whether its drive is
connected, and whether the last try failed. "Copy checked" means the file on the
drive matches what was made. It does **not** mean a restore was tried.

## Get it back

Choose **Restore Bede**, pick the backup and type your restore code. Bede shows
when the backup was made and how many children and records it holds, next to
what is on the computer now, and waits for your yes.

- A wrong code or damaged file changes nothing.
- What is on the computer is saved first. It opens with the restore code you
  just typed, not necessarily this computer's own. To undo a restore, restore
  the file named `before-restore-…` that Bede tells you about.
- Restoring an older backup does not change your restore code. Backups made
  afterwards still use this computer's own code. A new or wiped computer has
  none, so it takes the code you just typed.
- If a restore fails part way, Bede puts things back and says so.
- On a new or wiped computer, install Bede first, then restore.
- After restoring, your Bede PIN and Recovery Kit are the ones from the day of
  the backup. A fingerprint sign-in may not move to a new computer; use your PIN
  with the Recovery Kit or an authenticator code.

## What Bede does and does not protect

- Bede checks the files you upload by their content and rebuilds pictures.
- Bede **is not antivirus** and does not scan your computer.
- Keep your computer's own protection on (Windows Defender on Windows, the
  built-in protection on a Mac) and install system updates.
- A backup is only useful if you have restored from it. Try it once.

Not in the backup: the AI model files, which download again.
If your data is with an online database provider, use that provider's backups.

---

## En español

**Guardar una copia** (*Back up Bede*) guarda todo: los registros de sus hijos,
sus ajustes y claves, y el certificado en el que confían sus tabletas.

La primera vez, Bede muestra un **código de restauración**. Escríbalo en papel,
guárdelo lejos de la computadora y vuelva a escribirlo para comprobarlo. Sin él
nadie puede abrir sus copias. **No es el Kit de recuperación**, que sirve para
volver a entrar y se usa con su PIN. Guarde los dos.

Guarde en una memoria USB y desconéctela. Hágalo cada semana y antes de
actualizar. "Archivo comprobado" significa que la copia coincide; **no** que se
haya probado restaurarla. Para recuperar, elija **Restaurar Bede**, escoja la
copia y escriba el código. Bede muestra qué contiene y espera su confirmación.
En una computadora nueva, instale Bede primero.
Restaurar una copia antigua no cambia su código de restauración: las copias
nuevas siguen usando el de esta computadora. Una computadora nueva toma el que
acaba de escribir.

Bede **no es un antivirus**. Mantenga activada la protección de su computadora e
instale las actualizaciones del sistema.

## A backup remembers a child you have since deleted

Deleting a child removes them from this computer, not from backup files made
before. Restoring one of those brings the child back. Delete the older backup
files, or delete the child again after restoring.
