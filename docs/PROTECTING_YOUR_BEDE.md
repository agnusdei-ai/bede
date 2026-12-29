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

Choose **Restore from a backup…** (in a menu: **Restore Bede**), pick the backup
and type your Recovery Kit (or the restore code, for an older backup). Bede
shows when the backup was made and how many children and records it holds, next
to what is on the computer now, and waits for your yes.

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
- If a Mac says Bede's settings file is missing or damaged, see the next part.
- On a new or wiped computer, install Bede first, then restore. The backup file
  and the Kit are enough.
- After restoring, your Bede PIN is the one from the day of the backup. A
  fingerprint sign-in may not move to a new computer; use your PIN with the
  Recovery Kit or an authenticator code.

## If the settings file is missing or damaged (Mac)

Bede keeps its settings in one file. Without it Bede cannot start, but your
records are still on the Mac. Do not delete anything.

1. Open the Bede Installer app and choose **Restore from a backup…**
2. Pick your **newest** backup and type your Recovery Kit (or the restore code,
   for an older backup).

Bede first tests that backup's settings with the records on the Mac.

- **They belong together:** Bede starts again with the records on the Mac,
  including work done after the backup. If you changed a setting after the
  backup, change it again. This also works if only the database's password is a
  different one.
- **They do not:** Bede changes nothing and asks you. Choose **Cancel** if you
  have a newer backup to try. If you choose **OK**, the records are replaced by
  the backup's, and work done after its date is lost. Bede first keeps a copy of
  what was there and checks that it opens; if it cannot, it stops. That copy
  cannot be restored by itself, because its settings file is lost. Do not delete
  it; if you need it, write to bede@agnusdei.ai.
- **There are no children's records on the Mac:** Bede says so, and there is
  nothing to lose.
- **Bede cannot tell:** it stops and changes nothing.

If Bede is cut off part way, choose **Restore from a backup…** again. It puts
the records back the way they were before it starts.

Without a backup and its Kit, Bede cannot do this. Do not delete anything, and
write to bede@agnusdei.ai. On Linux and Windows, write to us too.

This has been tested only with a stand-in for Docker. It has not yet been tried
on a real Mac.

## What Bede tells you in Parent Setup

Parent Setup shows a short notice to adults when the last complete backup is
more than 14 days old (two weekly backups), when Bede has no record of one, or
when you have not yet typed your Recovery Kit to show that you have it. Only a
backup that finished counts. Bede cannot see whether the USB drive still has the
file. After you restore, make a new backup. On Windows, Parent Setup does not show
this notice, because Bede cannot tell there; the Bede window shows it instead.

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
necesita un Kit para hacer copias.** Si entra con contraseña, elija **Help me
sign in** (ayuda para entrar; en Linux, **Ayúdeme a entrar a Bede**) y configure
la entrada; eso le da el Kit y reemplaza la contraseña. Bede ya no crea códigos
de restauración. Si tiene uno, guárdelo: las copias hechas con él todavía lo
necesitan.

Guarde en una memoria USB y desconéctela. Hágalo cada semana. "Archivo
comprobado" significa que la copia coincide; **no** que se haya probado
restaurarla. Para recuperar, elija **Restore from a backup…** (en un menú:
**Restaurar Bede**), escoja la copia y escriba su Kit (o el código, para una
copia anterior). Bede muestra qué contiene y espera su confirmación. En una
computadora nueva, instale Bede primero. Restaurar una copia antigua no cambia
su Kit de recuperación.

En Mac y Linux, Bede le avisa si no pudo copiar el certificado en el que confían
sus tabletas. La copia sirve; después de restaurarla, quizá tenga que volver a confiar
en Bede en cada tableta.

**Versiones nuevas.** Por ahora, la aplicación Bede Installer para Mac, el
instalador de Windows y el paquete de Linux no pueden actualizar un Bede que ya
está configurado. Si abre una versión distinta, se detiene y no cambia nada.
Siga usando el Bede que tiene. No lo quite ni borre su carpeta para poner uno
más nuevo. Si tiene preguntas, escriba a bede@agnusdei.ai.

**Si en una Mac Bede dice que su archivo de ajustes falta o está dañado**, no
borre nada: sus registros siguen en la Mac. Abra la aplicación Bede Installer,
elija **Restore from a backup…** (restaurar), escoja su copia **más reciente** y
escriba su Kit. Bede prueba primero los ajustes de esa copia con los registros de
la Mac.

- **Si corresponden**, Bede vuelve a funcionar con los registros de la Mac,
  incluido el trabajo hecho después de la copia. Si cambió algún ajuste después,
  cámbielo otra vez.
- **Si no corresponden**, Bede no cambia nada y le pregunta. Elija **Cancel**
  (cancelar) si tiene una copia más reciente. Si elige **OK**, los registros se
  reemplazan por los de la copia y se pierde el trabajo posterior a su fecha.
  Antes Bede guarda una copia de lo que había y comprueba que se abre; si no
  puede, se detiene. Esa copia no se puede restaurar por sí sola, porque falta su
  archivo de ajustes. No la borre; si la necesita, escriba a bede@agnusdei.ai.
- **Si no hay registros de niños en la Mac**, Bede lo dice: no hay nada que perder.
- **Si Bede no puede saberlo**, se detiene y no cambia nada.

Si se interrumpe, elija **Restore from a backup…** otra vez. Sin una copia y su
Kit, Bede no puede hacer esto: escriba a bede@agnusdei.ai. En Linux y Windows,
escríbanos también. Esto solo se ha probado con un sustituto de Docker; todavía
no se ha probado en una Mac real.

**Aviso en la configuración para padres.** Bede avisa a los adultos si la última
copia completa tiene más de 14 días, si no tiene registro de ninguna, o si usted
aún no ha escrito su Kit para mostrar que lo tiene. Solo cuenta una copia que
terminó. Bede no puede ver si la memoria USB todavía tiene el archivo. Después de
restaurar, haga una copia nueva. En Windows no aparece este aviso, porque ahí Bede
no puede saberlo; lo muestra la ventana de Bede.

Bede **no es un antivirus**. Mantenga activada la protección de su computadora e
instale las actualizaciones del sistema.

## A backup remembers a child you have since deleted

Deleting a child removes them from this computer, not from backup files made
before. Restoring one of those brings the child back. Delete the older backup
files, or delete the child again after restoring.
