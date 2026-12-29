# Protecting your Bede

## Make a backup

**Back up Bede** saves everything: your children's records, your settings and
keys, and the certificate your tablets trust.

| Computer | Where the button is |
|---|---|
| Mac | **Back up Bede** in the Bede Installer app |
| Windows | Start menu, **Back up Bede** |
| Linux | App menu, **Back up Bede** |

You get your Recovery Kit when you set up sign-in. On the first backup, and
every three months after, Bede asks you to type it so you know you still have it.

**One Recovery Kit does both jobs.** It gets you back into Bede (with your Bede
PIN) and it opens your backups (on its own). It is 8 groups of 4. Print it or
write it down, and keep it apart from the computer and the backup drive. A
backup contains everything, so anyone with the file **and** the Kit can read it.

- The backup file's name ends in the Kit's ID, such as `-kit-3FA2B1`.
- If you get a new Kit, **keep your previous one**: backups made before the
  replacement still need it. A new Kit does not protect old copies if the old Kit
  was seen by someone else.
- **Bede needs a Kit before it can back up.** If you sign in with a parent
  password, choose **Help me sign in to Bede** and set up sign-in. That gives you
  the Kit and replaces the password.
- Bede no longer makes restore codes. If you have one, **keep it**: backups made
  with it still need it.

Save to a USB drive, then unplug it. Ransomware can destroy a backup that stays
connected to the computer. Do this every week.

**What Bede tells you.** The date of the last backup, whether its drive is
connected, and whether the last try failed. "Copy checked" means the file on the
drive matches what was made. It does **not** mean a restore was tried.

On a Mac or Linux computer, Bede says so if it could not copy the certificate
your tablets trust. The backup is still good; after restoring it you may need to
trust Bede again on each tablet.

## Newer versions

Today, the Bede Installer app for Mac, the Windows release installer and the
Linux package cannot update a Bede that is already set up. If you open a
different version, it stops and changes nothing. Keep using the Bede you have.
Do not remove it or delete its folder to make room for a newer one. Questions:
bede@agnusdei.ai.

## Get it back

Choose **Restore from a backup…** (in a menu: **Restore Bede**), pick the backup and type your Recovery Kit (or the
restore code, for an older backup). Bede shows when the backup was made and how
many children and records it holds, next to what is on the computer now, and
waits for your yes.

- A wrong Kit or damaged file changes nothing.
- What is on the computer is saved first. It opens with what you just typed. To
  undo a restore, restore the file named `before-restore-…` that Bede tells you
  about.
- Restoring an older backup does not change your Recovery Kit. A computer
  without one takes the Kit from the backup.
- If Bede cannot read this computer's Kit, the restore stops before changing
  anything. If the records are damaged, only a backup made with the last Kit
  restores in place; for any other, restore on another computer with a new Bede, or write to
  bede@agnusdei.ai. Do not delete anything first.
- If a restore fails part way, Bede puts things back and says so.
- If Bede says its settings file is missing, Restore cannot run on that
  computer yet. Do not delete anything. Keep your backups and your Kit, and
  write to bede@agnusdei.ai.
- On a new or wiped computer, install Bede first, then restore. The backup file
  and the Kit are enough.
- After restoring, your Bede PIN is the one from the day of the backup. A
  fingerprint sign-in may not move to a new computer; use your PIN with the
  Recovery Kit or an authenticator code.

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

**Un solo Kit de recuperación sirve para las dos cosas:** para volver a entrar
(con su PIN) y para abrir sus copias (solo). Imprímalo o anótelo y guárdelo
lejos de la computadora y del disco de respaldo. Si obtiene un Kit nuevo,
**guarde el anterior**: las copias hechas antes todavía lo necesitan. **Bede
necesita un Kit para hacer copias.** Si entra con contraseña, elija **Ayúdame a
entrar en Bede** y configure la entrada; eso le da el Kit y reemplaza la
contraseña. Bede ya no crea códigos de restauración. Si tiene uno, guárdelo: las
copias hechas con él todavía lo necesitan.

Guarde en una memoria USB y desconéctela. Hágalo cada semana. "Archivo comprobado" significa que la copia coincide; **no** que se
haya probado restaurarla. Para recuperar, elija **Restaurar Bede**, escoja la
copia y escriba su Kit (o el código, para una copia anterior). Bede muestra qué
contiene y espera su confirmación. En una computadora nueva, instale Bede
primero. Restaurar una copia antigua no cambia su Kit de recuperación.

En Mac y Linux, Bede le avisa si no pudo copiar el certificado en el que confían
sus tabletas. La copia sirve; después de restaurarla, quizá tenga que volver a confiar
en Bede en cada tableta.

**Versiones nuevas.** Por ahora, la aplicación Bede Installer para Mac, el
instalador de Windows y el paquete de Linux no pueden actualizar un Bede que ya
está configurado. Si abre una versión distinta, se detiene y no cambia nada.
Siga usando el Bede que tiene. No lo quite ni borre su carpeta para poner uno
más nuevo. Si tiene preguntas, escriba a bede@agnusdei.ai.

**Si Bede dice que falta su archivo de ajustes**, todavía no se puede restaurar
en esa computadora. No borre nada. Guarde sus copias y su Kit, y escriba a
bede@agnusdei.ai.

Bede **no es un antivirus**. Mantenga activada la protección de su computadora e
instale las actualizaciones del sistema.

## A backup remembers a child you have since deleted

Deleting a child removes them from this computer, not from backup files made
before. Restoring one of those brings the child back. Delete the older backup
files, or delete the child again after restoring.
