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
Do not remove it or delete its folder to make room for a newer one.

To move to a newer Bede:

1. **Make a backup with the Bede you have now**, before you open the newer one.
   Keep your Recovery Kit with it.
2. On a computer that has no Bede yet, install the newer one and choose
   **Restore from a backup…**.
3. Keep the old computer as it is until you have seen your records in the new one.

To move on the same computer, write to us first: bede@agnusdei.ai. The newer
Bede stops there, and we will help you.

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
   Bede first looks for its settings on the Mac itself. If it finds settings that
   open your records, it puts them back and starts, and you need no backup. If it
   says that some settings may be missing or older, check the ones it names.
2. If it asks for a backup, pick your **newest** one and type your Recovery Kit (or the restore code,
   for an older backup).

Bede tests that backup's settings with the records on the Mac.

- **They belong together:** Bede starts again with the records on the Mac,
  including work done after the backup. If you changed a setting after the
  backup, change it again. This also works if only the database's password is a
  different one.
- **They do not:** Bede changes nothing and asks you. Choose **Cancel** if you
  have a newer backup to try. If you choose **OK**, the records are replaced by
  the backup's, and work done after its date is no longer in Bede. The records
  that were there stay on the Mac (see "Records kept on the Mac" below). Bede
  also keeps a file with a copy of them and checks that it opens; if it cannot,
  it stops. That file cannot be restored by itself, because its settings file is
  lost. Do not delete it.
- **There are no children's records on the Mac:** Bede says so, and there is
  nothing to lose.
- **Bede cannot tell:** it stops and changes nothing.

If Bede is cut off part way, choose **Restore from a backup…** again. It puts
the records back the way they were before it starts.

If the settings are not on the Mac and you have no backup and Kit that open,
Bede cannot do this. Do not delete anything, and write to bede@agnusdei.ai. On
Linux and Windows, write to us too.

## Records kept on the Mac after a restore

Sometimes a restore cannot make a copy that opens by itself: the settings file
was lost, or you chose to go on without a copy. Then the records that were there
stay on the Mac, and Bede tells you how much space they take. It is about as much
as your records take now, once for each such restore.

- **To go back to them,** choose **Restore from a backup…** Bede asks you first.
  If their settings were lost, pick a backup whose settings open them, and Bede
  asks then.
- **Bede never deletes them for you,** in a later restore, backup or install, or
  with **Remove**. When you go back to them, the records you were using take their
  place and are kept the same way. To delete them, write to bede@agnusdei.ai.

If a restore is cut off, Bede stays closed until you choose **Restore from a
backup…**, so nobody works in the wrong records. If Bede cannot ask its records
whether that happened, it says so and does not start.

Linux, Windows and a school's Bede do the same: choose **Restore** again. If Bede
had not been opened yet, your records go back the way they were. If it had, Bede
finishes that restore, so work you did since stays.

This has been tested only with a stand-in for Docker. It has not yet been tried
on a real Mac or a real Windows computer.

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
más nuevo.

Para pasar a un Bede más nuevo:

1. **Haga una copia con el Bede que tiene ahora**, antes de abrir el más nuevo.
   Guarde con ella su Kit de recuperación.
2. En una computadora que todavía no tenga Bede, instale el más nuevo y elija
   **Restore from a backup…** (restaurar).
3. No toque la computadora anterior hasta que haya visto sus registros en la nueva.

Para hacerlo en la misma computadora, escríbanos antes: bede@agnusdei.ai. Ahí el
Bede más nuevo se detiene, y le ayudaremos.

**Si en una Mac Bede dice que su archivo de ajustes falta o está dañado**, no
borre nada: sus registros siguen en la Mac. Abra la aplicación Bede Installer,
elija **Restore from a backup…** (restaurar). Bede busca primero sus ajustes en la
propia Mac: si encuentra unos que abren sus registros, los vuelve a poner y
arranca, sin necesidad de una copia. Si dice que algunos ajustes pueden faltar o
ser anteriores, revise los que menciona. Si le pide una copia, escoja la **más
reciente** y escriba su Kit. Bede prueba los ajustes de esa copia con los
registros de la Mac.

- **Si corresponden**, Bede vuelve a funcionar con los registros de la Mac,
  incluido el trabajo hecho después de la copia. Si cambió algún ajuste después,
  cámbielo otra vez.
- **Si no corresponden**, Bede no cambia nada y le pregunta. Elija **Cancel**
  (cancelar) si tiene una copia más reciente. Si elige **OK**, los registros se
  reemplazan por los de la copia y el trabajo posterior a su fecha ya no está en
  Bede. Los registros que había siguen en la Mac (vea abajo). Bede también guarda
  un archivo con una copia de ellos y comprueba que se abre; si no puede, se
  detiene. Ese archivo no se puede restaurar por sí solo, porque faltan sus
  ajustes. No lo borre.
- **Si no hay registros de niños en la Mac**, Bede lo dice: no hay nada que perder.
- **Si Bede no puede saberlo**, se detiene y no cambia nada.

Si se interrumpe, elija **Restore from a backup…** otra vez. Si los ajustes no
están en la Mac y no tiene una copia y un Kit que abran, Bede no puede hacer esto:
no borre nada y escriba a bede@agnusdei.ai. En Linux y Windows, escríbanos también. Esto solo se ha probado con un sustituto de Docker; todavía
no se ha probado en una Mac real.

**Registros que siguen en la Mac después de restaurar.** Si se perdió el archivo de
ajustes, o si usted decidió seguir sin una copia, los registros que había siguen
en la Mac y Bede le dice cuánto espacio ocupan: más o menos lo mismo que sus
registros actuales, por cada restauración así. Para volver a ellos, elija
**Restore from a backup…** y Bede se lo preguntará primero; si se perdieron sus
ajustes, escoja una copia cuyos ajustes los abran. Bede nunca los borra por usted,
ni con **Remove** (quitar). Cuando vuelve a ellos, los que estaba usando ocupan su
lugar y se guardan de la misma manera. Un niño que
usted borre después seguirá en ellos. Para borrarlos, escriba a bede@agnusdei.ai.
Si una restauración se interrumpe, Bede sigue cerrado hasta que elija **Restore
from a backup…**; así nadie trabaja en los registros equivocados. En Linux, en
Windows y en el Bede de una escuela es igual: elija **Restaurar** otra vez. Si Bede
aún no se había abierto, sus registros vuelven a quedar como estaban. Si ya se había
abierto, Bede termina esa restauración y lo que hizo desde entonces se conserva.
Tampoco se ha probado todavía en una computadora real con Windows.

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
files, or delete the child again after restoring. The same is true of records
kept on the Mac after a restore: a child you delete later is still in them.
