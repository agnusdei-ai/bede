#Requires -Version 5.1
<#
.SYNOPSIS
  Bede's window on Windows: set up, open, and "Help me sign in".

  A family never types or reads a command. Every container step runs hidden
  behind one window with plain English or Spanish wording; what went wrong is
  written to %LOCALAPPDATA%\Bede\logs\bede-window.log for a helper.

  Used by both installers: BedeSetup (a source checkout in
  %LOCALAPPDATA%\Bede\app) and BedeRelease (the sealed operator payload).

  This file has non-English text and MUST stay saved as UTF-8 with a byte
  order mark, or Windows PowerShell 5.1 garbles the accents.
#>

[CmdletBinding()]
param(
    [ValidateSet('Menu', 'Setup', 'Install', 'SignInHelp', 'Backup', 'Restore')]
    [string]$Action = 'Menu',
    [string]$BedeFolder,
    [switch]$FirstTime,
    [switch]$SelfTest,
    [ValidateSet('', 'en', 'es')]
    [string]$Language = ''
)

$ErrorActionPreference = 'Stop'

# Everything in this region is pure (no window, no container engine) so the
# tests can run it on its own.
#region bede-logic
$BedeText = @{
    en = @{
        title        = 'Bede'
        welcome      = 'What would you like to do?'
        setUp        = 'Set up Bede'
        openBede     = 'Open Bede'
        signInHelp   = 'Help me sign in'
        close        = 'Close'
        areYouAdult  = 'This lets the grown-up in charge of Bede choose a new PIN and sign-in.' + "`r`n`r`n" + 'Is that you?'
        nothingDone  = 'Nothing was changed.'
        engine_restart        = 'Windows needs to restart to finish preparing this computer. Restart it, then open Bede again.'
        engine_declined       = 'Bede needs your approval to turn on a part of Windows that it runs on. Nothing was changed. Open Bede again and choose Yes when Windows asks.'
        engine_virtualization = 'This computer has "virtualization" turned off, and Bede needs it. It is a setting in the computer''s start-up menu (BIOS). Write to bede@agnusdei.ai and we will help you turn it on.'
        engine_damaged        = 'A file that came with Bede is missing or damaged, so nothing was changed. Download the Bede installer again and run it.'
        engine_failed         = 'The program Bede runs on did not start. Restart this computer, then open Bede again. If it happens again, write to bede@agnusdei.ai.'
        engine_older_bede     = 'An older version of Bede was set up on this computer, and its records are not in this one yet. Nothing was changed. Do not delete anything and do not uninstall any programs. Keep your backups and your Recovery Kit, and write to bede@agnusdei.ai. We will help you move your records.'
        startEngine  = 'Starting the program Bede runs on. This can take a few minutes...'
        preparing    = 'Getting this computer ready. The first time can take a while...'
        restart      = 'Restart your computer to finish, then open "Bede Setup" again.'
        browser      = 'Answer the questions in your web browser. This window continues when you finish.'
        declined     = 'Setup was not completed. Consent was not given or setup was canceled. Nothing was started. To continue later, choose Set up Bede.'
        starting     = 'Starting Bede. The first time can take several minutes...'
        notStarted   = 'Bede did not start. Restart your computer and try again.'
        ready        = 'Bede is ready.'
        opening      = 'Opening the sign-in page in your browser. It works once, for 30 minutes.'
        alreadySet   = 'Sign-in is already set up.'
        notInstalled = 'Bede is not set up on this computer yet.'
        failed       = 'Something went wrong. A helper can read the details here:'
        installWhere = 'Is this Bede for your family at home?' + "`r`n`r`n" + 'Choose No only for an approved school campus.'
        campusAsk    = 'Type your approved campus ID.'
        badCampus    = 'That campus ID is not valid.'
        busy         = 'Please wait until Bede finishes.'
        backUp       = 'Back up Bede'
        restore      = 'Restore from a backup...'
        remoteData   = 'This Bede keeps its data with an online provider. Use that provider''s backups.'
        chooseFolder  = 'Choose where to keep backups (a USB drive is best).'
        saving        = 'Saving the backup. Do not turn off the computer...'
        saved         = 'Backup saved to {0}. The copy matches what was made. This is not a restore test. Unplug the drive and keep it somewhere else.'
        backupFailed  = 'The backup did not work. Nothing on this computer was changed, and earlier backups are as they were. Details:'
        otherRun      = 'Another backup or restore is running. Wait for it to finish.'
        pickFile      = 'Choose the backup to restore.'
        codeAsk       = 'Type your Recovery Kit. For an older backup, type the restore code it was made with.'
        wrongCode     = 'That Kit or code does not open this backup, or the file is damaged. Nothing was changed.'
        sumMade       = 'Backup made'
        sumOther      = 'from another version of Bede'
        sumFile       = 'In the backup'
        sumNow        = 'On this computer now'
        sumChildren   = 'children'
        sumRecords    = 'records'
        unknown       = 'not known'
        replaceAsk    = 'Restoring REPLACES what is on this computer with the backup: records, settings, keys, sign-in PIN and certificate. A computer that already has a Recovery Kit keeps it. What is here now is saved first. Continue?'
        noSafety      = 'What is here now could not be read, so it cannot be saved as a backup first. Restore anyway?'
        restoring     = 'Restoring. Do not turn off the computer...'
        restored      = 'Bede has been restored and is answering.'
        counted       = 'Counted again after restoring'
        differ        = 'The numbers differ from the backup. Open Bede and check your records.'
        unchanged     = 'The restore did not work. Nothing was changed. Details:'
        rolledBack    = 'The restore did not work. Bede was put back the way it was before. Details:'
        brokenRestore = 'The restore did not finish and Bede may not start. What was there before is saved here. Choose Restore and pick it:'
        keptAt        = 'What was here before is saved here (it opens with what you just typed)'
        kitCheck      = 'Type your Recovery Kit so we know you still have it. It is what opens your backups.'
        kitMissing    = 'That does not match. The backup will be made, but only your Recovery Kit opens it. If you lost it, use Help me sign in to Bede to get a new one.'
        kitOpens      = 'This backup opens with the Kit marked'
        kitSame       = 'Future backups open with the Recovery Kit you just typed.'
        kitOwn        = 'This computer keeps its own Recovery Kit, and future backups open with it. Kit:'
        stKit         = 'Recovery Kit confirmed'
        stNoKit       = 'Recovery Kit not confirmed yet.'
        kitFirst      = 'Backups open with your Recovery Kit, and this computer does not have one yet. Choose Help me sign in to Bede, set up sign-in, and keep the Kit it shows.'
        kitPassword   = 'Setting up sign-in replaces your parent password.'
        kitKeepOld    = 'Keep your restore code: backups made with it still need it.'
        kitMoved      = 'Your Recovery Kit replaces your restore code. New backups open with your Kit, not the restore code. Keep the old restore code: backups made with it still need it. Kit:'
        kitUnread     = 'Bede could not read this computer''s Recovery Kit, so the restore stopped before replacing anything. Check that Bede is running, then try again. If its records are damaged, do not delete anything, and write to bede@agnusdei.ai.'
        kitLost       = 'This computer''s records no longer hold its Recovery Kit, so only a backup made with that Kit can be restored here. Nothing was changed. For another backup, restore on another computer with a new Bede, or write to bede@agnusdei.ai. Kit:'
        kitFrom       = 'Future backups open with the Recovery Kit from this backup. Kit:'
        kitNeeded     = 'This computer has no Recovery Kit yet. Before the next backup, choose Help me sign in to Bede and set up sign-in. Keep this restore code: the backup you restored still needs it.'
        interrupted   = 'An earlier restore did not finish. Choose Restore first. What was there before it is saved here:'
        undo          = 'A restore did not finish. Do not delete anything. Choose Restore from a backup: Bede first puts your records back the way they were.'
        undoFailed    = 'A restore did not finish, and Bede could not put the records back the way they were. Do not delete anything. Restart this computer, then choose Restore from a backup again. If this happens again, write to bede@agnusdei.ai. Details:'
        undone        = 'An earlier restore had not finished. Bede put your records back the way they were before it.'
        undoneKept    = 'If you used Bede after that restore, write to bede@agnusdei.ai before you go on: that work is kept separately.'
        finished      = 'An earlier restore was one step from done. Bede has now finished it, and you can use Bede.'
        keptThen      = 'What was here before that restore is saved here (it opens with what you typed for it)'
        earlier       = 'An earlier restore had not finished. What was there before it is saved here:'
        stNever       = 'Never backed up.'
        stLast        = 'Last successful backup'
        stWhere       = 'Saved to'
        connect       = 'Connect {0}, then try again.'
        elsewhere     = 'Choose a different place instead?'
        stNote        = '(copy checked, restore not tested)'
        stAway        = 'The drive with it is not connected now.'
        stFailed      = 'The last try did not work'
        stRestored    = 'Last restore on this computer'
        details       = 'Details for a helper:'
        # What Install-Bede.ps1 reports, by name.
        result_engine = 'The program Bede runs on is not answering, so setup did not finish. Your records were not changed. Restart this computer, then try again.'
        result_engine_type = 'This Bede is for a different kind of processor than this computer has, so setup stopped. Your records were not changed. Write to bede@agnusdei.ai for help.'
        result_package = 'This copy of Bede is damaged or incomplete, so setup stopped before changing anything. Your records were not changed. Download the installer again, then run it.'
        result_other_version = 'Another version of Bede is already set up on this computer, so setup stopped and left it as it is. Your records were not changed. Do not delete anything. To change versions, write to bede@agnusdei.ai.'
        result_unknown_settings = 'This computer has Bede settings that this installer does not recognize, so setup stopped and left them as they are. Your records were not changed. Do not delete anything, and write to bede@agnusdei.ai.'
        result_download = 'Bede could not finish downloading. Your records were not changed. Check the internet connection and the free space on this computer, then try again.'
        result_records_unknown = 'Bede could not tell whether this computer already has Bede records, so setup stopped. Your records were not changed. Restart this computer, then try again.'
        result_older_bede    = 'An older version of Bede was set up on this computer, and its records are not in this one yet. Nothing was changed. Do not delete anything and do not uninstall any programs. Keep your backups and your Recovery Kit, and write to bede@agnusdei.ai. We will help you move your records.'
        result_lost_settings = 'The settings file is missing, but this computer still has Bede records. Your records were not changed. Do not delete anything. Keep your backups and your Recovery Kit, and write to bede@agnusdei.ai for help.'
        result_unfinished_restore = 'A restore did not finish, so Bede was not started. Do not delete anything. Choose Restore from a backup: Bede first puts your records back the way they were. If you need help, write to bede@agnusdei.ai.'
        result_wizard = 'The setup pages did not open, or your answers were not saved, so Bede was not started. Your records were not changed. Restart this computer, then try again.'
        result_lan_address = 'The home network address in your answers is not a private one, so Bede was not started. Your records were not changed. Write to bede@agnusdei.ai for help.'
        result_start = 'Your settings are saved, but Bede did not start. No records were deleted. Do not delete anything. Restart your computer, then choose Open Bede. If it happens again, write to bede@agnusdei.ai.'
        result_health = 'Bede was started, but it is not answering securely yet. No records were deleted. Do not delete anything. Wait a few minutes, then choose Open Bede. If it happens again, write to bede@agnusdei.ai.'
        result_backup_model_missing = 'Bede is ready, but the AI model it was set up with is not on this computer''s model server, so lessons are using the backup provider you set up.'
        result_backup_model = 'Bede is ready, but the AI model on this computer is not answering, so lessons are using the backup provider you set up. Make sure Ollama is open.'
        result_model_missing = 'Bede is running, but the AI model it was set up with is not on the model server, so lessons will not start until it is.'
        result_model_quiet = 'Bede is running, but it cannot reach its AI model, so lessons will not start yet. Make sure Ollama is open; Bede will keep trying on its own.'
        result_model_unknown = 'Bede is running, but it could not yet confirm it can reach its AI model.'
    }
    es = @{
        title        = 'Bede'
        welcome      = '¿Qué desea hacer?'
        setUp        = 'Configurar Bede'
        openBede     = 'Abrir Bede'
        signInHelp   = 'Ayúdeme a entrar'
        close        = 'Cerrar'
        areYouAdult  = 'Esto permite a la persona adulta a cargo de Bede elegir un PIN y un acceso nuevos.' + "`r`n`r`n" + '¿Es usted?'
        nothingDone  = 'No se cambió nada.'
        engine_restart        = 'Windows necesita reiniciarse para terminar de preparar esta computadora. Reiníciela y vuelva a abrir Bede.'
        engine_declined       = 'Bede necesita su permiso para activar una parte de Windows en la que funciona. No se cambió nada. Vuelva a abrir Bede y elija Sí cuando Windows pregunte.'
        engine_virtualization = 'Esta computadora tiene desactivada la "virtualización", y Bede la necesita. Es un ajuste del menú de arranque de la computadora (BIOS). Escriba a bede@agnusdei.ai y le ayudaremos a activarla.'
        engine_damaged        = 'Falta un archivo que venía con Bede o está dañado, así que no se cambió nada. Descargue de nuevo el instalador de Bede y ejecútelo.'
        engine_failed         = 'El programa en el que funciona Bede no se inició. Reinicie esta computadora y vuelva a abrir Bede. Si ocurre otra vez, escriba a bede@agnusdei.ai.'
        engine_older_bede     = 'En esta computadora se configuró una versión anterior de Bede, y sus registros todavía no están en esta. No se cambió nada. No borre nada ni desinstale ningún programa. Guarde sus copias y su Kit de recuperación, y escriba a bede@agnusdei.ai. Le ayudaremos a pasar sus registros.'
        startEngine  = 'Iniciando el programa en el que funciona Bede. Puede tardar unos minutos...'
        preparing    = 'Preparando esta computadora. La primera vez puede tardar...'
        restart      = 'Reinicie la computadora para terminar y vuelva a abrir "Bede Setup".'
        browser      = 'Conteste las preguntas en su navegador. Esta ventana continúa cuando termine.'
        declined     = 'La configuración no se completó. No se dio el consentimiento o se canceló. No se inició nada. Para continuar después, elija Configurar Bede.'
        starting     = 'Iniciando Bede. La primera vez puede tardar varios minutos...'
        notStarted   = 'Bede no inició. Reinicie la computadora e inténtelo de nuevo.'
        ready        = 'Bede está listo.'
        opening      = 'Abriendo la página de acceso en su navegador. Funciona una sola vez, durante 30 minutos.'
        alreadySet   = 'El acceso ya está configurado.'
        notInstalled = 'Bede todavía no está configurado en esta computadora.'
        failed       = 'Algo salió mal. Quien le ayude puede ver los detalles aquí:'
        installWhere = '¿Este Bede es para su familia en casa?' + "`r`n`r`n" + 'Elija No solo para un plantel escolar aprobado.'
        campusAsk    = 'Escriba el ID de su plantel aprobado.'
        badCampus    = 'Ese ID de plantel no es válido.'
        busy         = 'Espere a que Bede termine.'
        backUp       = 'Guardar una copia'
        restore      = 'Restaurar desde una copia...'
        remoteData   = 'Este Bede guarda sus datos con un proveedor en línea. Use las copias de seguridad de ese proveedor.'
        chooseFolder  = 'Elija dónde guardar las copias (una memoria USB es lo mejor).'
        saving        = 'Guardando la copia. No apague la computadora...'
        saved         = 'Copia de seguridad guardada en {0}. La copia coincide con lo creado. Esto no es una prueba de restauración. Desconecte el disco y guárdelo aparte.'
        backupFailed  = 'La copia no se pudo hacer. No se cambió nada en esta computadora y las copias anteriores siguen igual. Detalles:'
        otherRun      = 'Hay otra copia o restauración en curso. Espere a que termine.'
        pickFile      = 'Elija la copia que desea restaurar.'
        codeAsk       = 'Escriba su Kit de recuperación. Para una copia anterior, escriba el código de restauración con el que se hizo.'
        wrongCode     = 'Ese Kit o código no abre esta copia, o el archivo está dañado. No se cambió nada.'
        sumMade       = 'Copia hecha'
        sumOther      = 'de otra versión de Bede'
        sumFile       = 'En la copia'
        sumNow        = 'En esta computadora ahora'
        sumChildren   = 'niños'
        sumRecords    = 'registros'
        unknown       = 'no se sabe'
        replaceAsk    = 'Restaurar REEMPLAZA lo que hay en esta computadora con la copia: registros, ajustes, claves, PIN de entrada y certificado. Si esta computadora ya tiene un Kit de recuperación, lo conserva. Antes se guarda lo actual. ¿Continuar?'
        noSafety      = 'No se pudo leer lo actual, así que no se puede guardar antes. ¿Restaurar de todos modos?'
        restoring     = 'Restaurando. No apague la computadora...'
        restored      = 'Bede quedó restaurado y está respondiendo.'
        counted       = 'Contado otra vez después de restaurar'
        differ        = 'Los números no coinciden con la copia. Abra Bede y revise sus registros.'
        unchanged     = 'La restauración no funcionó. No se cambió nada. Detalles:'
        rolledBack    = 'La restauración no funcionó. Bede volvió a quedar como antes. Detalles:'
        brokenRestore = 'La restauración no terminó y puede que Bede no arranque. Lo que había antes está guardado aquí. Elija Restaurar y selecciónelo:'
        keptAt        = 'Lo que había antes está guardado aquí (se abre con lo que acaba de escribir)'
        kitCheck      = 'Escriba su Kit de recuperación para saber que aún lo tiene. Las copias se abren con él.'
        kitMissing    = 'No coincide. La copia se hará, pero solo se abre con su Kit de recuperación. Si lo perdió, elija Ayúdame a entrar en Bede para obtener uno nuevo.'
        kitOpens      = 'Esta copia se abre con el Kit marcado'
        kitSame       = 'Las próximas copias se abren con el Kit de recuperación que acaba de escribir.'
        kitOwn        = 'Esta computadora conserva su propio Kit de recuperación, y las próximas copias se abren con él. Kit:'
        stKit         = 'Kit de recuperación confirmado'
        stNoKit       = 'Kit de recuperación aún sin confirmar.'
        kitFirst      = 'Las copias se abren con su Kit de recuperación, y esta computadora todavía no tiene uno. Elija Ayúdame a entrar en Bede, configure la entrada y guarde el Kit que se muestra.'
        kitPassword   = 'Al configurar la entrada, se reemplaza su contraseña de padre o madre.'
        kitKeepOld    = 'Guarde su código de restauración: las copias hechas con él todavía lo necesitan.'
        kitMoved      = 'Su Kit de recuperación reemplaza a su código de restauración. Las copias nuevas se abren con su Kit, no con el código. Guarde el código anterior: las copias hechas con él todavía lo necesitan. Kit:'
        kitUnread     = 'Bede no pudo leer el Kit de recuperación de esta computadora, así que la restauración se detuvo antes de reemplazar nada. Compruebe que Bede esté funcionando y vuelva a intentarlo. Si sus registros están dañados, no borre nada y escriba a bede@agnusdei.ai.'
        kitLost       = 'Los registros de esta computadora ya no tienen su Kit de recuperación, así que aquí solo se puede restaurar una copia hecha con ese Kit. No se cambió nada. Para otra copia, restaure en otra computadora con un Bede nuevo, o escriba a bede@agnusdei.ai. Kit:'
        kitFrom       = 'Las próximas copias se abren con el Kit de recuperación de esta copia. Kit:'
        kitNeeded     = 'Esta computadora todavía no tiene Kit de recuperación. Antes de la próxima copia, elija Ayúdame a entrar en Bede y configure la entrada. Guarde este código de restauración: la copia que restauró todavía lo necesita.'
        interrupted   = 'Una restauración anterior no terminó. Elija Restaurar primero. Lo que había antes está guardado aquí:'
        undo          = 'Una restauración no terminó. No borre nada. Elija Restaurar desde una copia: Bede primero deja los registros como estaban.'
        undoFailed    = 'Una restauración no terminó y Bede no pudo dejar los registros como estaban. No borre nada. Reinicie la computadora y elija Restaurar desde una copia otra vez. Si vuelve a pasar, escriba a bede@agnusdei.ai. Detalles:'
        undone        = 'Una restauración anterior no había terminado. Bede dejó sus registros como estaban antes de ella.'
        undoneKept    = 'Si usó Bede después de esa restauración, escriba a bede@agnusdei.ai antes de seguir: ese trabajo está guardado aparte.'
        finished      = 'Una restauración anterior estaba por terminar. Bede acaba de completarla. Ya puede usar Bede.'
        keptThen      = 'Lo que había antes de esa restauración está guardado aquí (se abre con lo que usted escribió para ella)'
        earlier       = 'Una restauración anterior no había terminado. Lo que había antes de ella está guardado aquí:'
        stNever       = 'Nunca se ha guardado una copia.'
        stLast        = 'Última copia correcta'
        stWhere       = 'Guardada en'
        connect       = 'Conecte {0} y vuelva a intentarlo.'
        elsewhere     = '¿Prefiere elegir otro lugar?'
        stNote        = '(archivo comprobado, restauración no probada)'
        stAway        = 'Su memoria no está conectada ahora.'
        stFailed      = 'El último intento no funcionó'
        stRestored    = 'Última restauración en esta computadora'
        details       = 'Detalles para quien le ayude:'
        # Lo que informa Install-Bede.ps1, por nombre.
        result_engine = 'El programa en el que funciona Bede no responde, así que la configuración no terminó. Sus registros no cambiaron. Reinicie esta computadora e inténtelo de nuevo.'
        result_engine_type = 'Este Bede es para otro tipo de procesador que el de esta computadora, así que la configuración se detuvo. Sus registros no cambiaron. Escriba a bede@agnusdei.ai para recibir ayuda.'
        result_package = 'Esta copia de Bede está dañada o incompleta, así que la configuración se detuvo antes de cambiar nada. Sus registros no cambiaron. Descargue el instalador otra vez y ábralo.'
        result_other_version = 'Ya hay otra versión de Bede configurada en esta computadora, así que la configuración se detuvo y la dejó como está. Sus registros no cambiaron. No borre nada. Para cambiar de versión, escriba a bede@agnusdei.ai.'
        result_unknown_settings = 'Esta computadora tiene ajustes de Bede que este instalador no reconoce, así que la configuración se detuvo y los dejó como están. Sus registros no cambiaron. No borre nada y escriba a bede@agnusdei.ai.'
        result_download = 'Bede no terminó de descargarse. Sus registros no cambiaron. Revise la conexión a internet y el espacio libre de esta computadora, e inténtelo de nuevo.'
        result_records_unknown = 'Bede no pudo saber si esta computadora ya tiene registros de Bede, así que la configuración se detuvo. Sus registros no cambiaron. Reinicie esta computadora e inténtelo de nuevo.'
        result_older_bede    = 'En esta computadora se configuró una versión anterior de Bede, y sus registros todavía no están en esta. No se cambió nada. No borre nada ni desinstale ningún programa. Guarde sus copias y su Kit de recuperación, y escriba a bede@agnusdei.ai. Le ayudaremos a pasar sus registros.'
        result_lost_settings = 'Falta el archivo de ajustes, pero esta computadora todavía tiene registros de Bede. Sus registros no cambiaron. No borre nada. Guarde sus copias y su Kit de recuperación, y escriba a bede@agnusdei.ai para recibir ayuda.'
        result_unfinished_restore = 'Una restauración no terminó, así que Bede no se inició. No borre nada. Elija Restaurar desde una copia: Bede primero deja los registros como estaban. Si necesita ayuda, escriba a bede@agnusdei.ai.'
        result_wizard = 'Las páginas de configuración no se abrieron o sus respuestas no se guardaron, así que Bede no se inició. Sus registros no cambiaron. Reinicie esta computadora e inténtelo de nuevo.'
        result_lan_address = 'La dirección de la red de su casa que indicó no es privada, así que Bede no se inició. Sus registros no cambiaron. Escriba a bede@agnusdei.ai para recibir ayuda.'
        result_start = 'Sus ajustes están guardados, pero Bede no inició. No se borró ningún registro. No borre nada. Reinicie la computadora y elija Abrir Bede. Si vuelve a pasar, escriba a bede@agnusdei.ai.'
        result_health = 'Bede se inició, pero todavía no responde de forma segura. No se borró ningún registro. No borre nada. Espere unos minutos y elija Abrir Bede. Si vuelve a pasar, escriba a bede@agnusdei.ai.'
        result_backup_model_missing = 'Bede está listo, pero el modelo de IA que eligió no está en el servidor de modelos de esta computadora; las lecciones usan el proveedor de respaldo que se configuró.'
        result_backup_model = 'Bede está listo, pero el modelo de IA de esta computadora no responde; las lecciones usan el proveedor de respaldo que se configuró. Asegúrese de que Ollama esté abierto.'
        result_model_missing = 'Bede está funcionando, pero el modelo de IA que eligió no está instalado en el servidor de modelos. Las lecciones no empezarán hasta que lo esté.'
        result_model_quiet = 'Bede está funcionando, pero no puede comunicarse con su modelo de IA, así que las lecciones no empezarán todavía. Asegúrese de que Ollama esté abierto; Bede lo volverá a intentar por sí solo.'
        result_model_unknown = 'Bede está funcionando, pero todavía no se pudo confirmar que alcance su modelo de IA.'
    }
}

function Get-BedeLanguage {
    param([string]$Culture)
    if ($Culture -like 'es*') { return 'es' }
    return 'en'
}

function Get-BedeInstall {
    # Which Bede this is: a source checkout or a sealed release, and how to
    # address its containers. $null when the folder holds neither.
    param([Parameter(Mandatory)][string]$Folder)
    if (Test-Path -LiteralPath (Join-Path $Folder 'docker-compose.yml') -PathType Leaf) {
        return @{ Folder = $Folder; Kind = 'source'; Compose = @('compose'); Project = '' }
    }
    if (-not (Test-Path -LiteralPath (Join-Path $Folder 'compose.yaml') -PathType Leaf)) { return $null }
    $compose = @('compose', '--env-file', '.env', '-f', 'compose.yaml')
    $envPath = Join-Path $Folder '.env'
    if ((Test-Path -LiteralPath $envPath) -and
        (@(Get-Content -LiteralPath $envPath) -ccontains 'BEDE_LAN_ENABLED=true')) {
        $compose += @('-f', 'compose.lan.yaml')
    }
    $project = 'bede_homeschool_local'
    if ($Folder -match '[\\/]Campus[\\/]([^\\/]+)[\\/]bede-operator$') {
        $project = 'bede_campus_' + $Matches[1].Replace('-', '_')
    }
    return @{ Folder = $Folder; Kind = 'release'; Compose = $compose; Project = $project }
}

function Find-BedeInstall {
    # A set-up installation wins over one that only has its files.
    param([string]$Folder, [string]$ScriptRoot, [string]$LocalAppData)
    $candidates = @()
    if ($Folder) {
        $candidates += $Folder
    } else {
        if ($ScriptRoot) {
            $candidates += (Join-Path $ScriptRoot 'app')
            $candidates += [System.IO.Path]::GetFullPath((Join-Path $ScriptRoot '../..'))
        }
        if ($LocalAppData) {
            $bede = Join-Path $LocalAppData 'Bede'
            $candidates += (Join-Path $bede 'app')
            $candidates += (Join-Path $bede 'Homeschool/local/bede-operator')
            $campus = Join-Path $bede 'Campus'
            if (Test-Path -LiteralPath $campus) {
                $candidates += @(Get-ChildItem -LiteralPath $campus -Directory |
                    ForEach-Object { Join-Path $_.FullName 'bede-operator' })
            }
        }
    }
    $found = @($candidates | ForEach-Object { Get-BedeInstall -Folder $_ } | Where-Object { $_ })
    foreach ($install in $found) {
        if (Test-Path -LiteralPath (Join-Path $install.Folder '.env')) { return $install }
    }
    if ($found.Count -gt 0) { return $found[0] }
    return $null
}

function Get-EnrolLink {
    param([string[]]$Output)
    $links = @($Output | ForEach-Object {
        if ($_ -match '(https?://\S+/adult-enroll#\S+)') { $Matches[1] }
    })
    if ($links.Count -eq 0) { return $null }
    return $links[-1]
}

function Get-InstallMessage {
    # The wording for the result Install-Bede.ps1 named, or $null when it
    # stopped without naming one.
    param([string[]]$Output, [hashtable]$Text)
    $names = @($Output | ForEach-Object { if ($_ -cmatch '^BEDE_RESULT\|([a-z_]+)\s*$') { $Matches[1] } })
    if ($names.Count -eq 0) { return $null }
    switch -CaseSensitive ($names[-1]) {
        'ready'      { return $Text.ready }
        'canceled'   { return $Text.declined }
        'bad_campus' { return $Text.badCampus }
    }
    return $Text['result_' + $names[-1]]
}

function ConvertTo-BedeArgument {
    # Windows command-line quoting: a profile folder often has a space in it.
    param([string]$Value)
    if ($Value -ne '' -and $Value -notmatch '[\s"]') { return $Value }
    $escaped = $Value -replace '(\\*)"', '$1$1\"'
    $escaped = $escaped -replace '(\\+)$', '$1$1'
    return '"' + $escaped + '"'
}

# A restore that was cut off is told apart by what it wrote down, never by whether
# something can be read now (as in scripts/snapshot/snapshot.sh, Linux and Campus):
# .env.before-<number> is written before its first change, and the same number goes
# in snapshot-opened just before Bede is opened on the restored records, with that
# restore's own safety copy on the next line. Before that, put back what there was.
# After it, a family may have worked in them: finish the restore instead. Records
# that were in use are renamed, and dropped only when that copy holds them.
function Get-RestoreNotes {
    # Begun: the number of the last restore that saved the settings, or ''.
    param([Parameter(Mandatory)][string]$Folder)
    $begun = @(Get-ChildItem -LiteralPath $Folder -Force -File |
        Where-Object { $_.Length -gt 0 -and $_.Name -cmatch '^\.env\.before-[0-9]{14}$' } | Sort-Object Name)
    $notes = @{ Interrupted = Test-Path -LiteralPath (Join-Path $Folder 'snapshot-interrupted'); Begun = ''; Opened = ''; Copy = '' }
    if ($begun.Count -gt 0) { $notes.Begun = $begun[-1].Name.Substring('.env.before-'.Length) }
    $file = Join-Path $Folder 'snapshot-opened'
    if (Test-Path -LiteralPath $file) {
        $lines = @(Get-Content -LiteralPath $file -TotalCount 2 -Encoding UTF8)
        if ($lines.Count -gt 0) { $notes.Opened = $lines[0].Trim() }
        if ($lines.Count -gt 1) { $notes.Copy = $lines[1].Trim() }
    }
    # Until Bede was opened, what is there now is half of two things.
    $notes.NeverOpened = $notes.Interrupted -and $notes.Begun -and $notes.Begun -cne $notes.Opened
    return $notes
}

function Get-CutOffStep {
    # What the next Restore does first about the one before it:
    #   none      nothing was cut off          finish    Bede was opened on it: finish it
    #   swap      put the records and the settings back
    #   settings  the records are in place: put the settings back
    #   choose    nothing says how far it got: go on to choosing a backup
    #   stuck     no records where they should be: stop, and delete nothing
    # An older Bede left no number, and its copy of the settings only sometimes.
    param([hashtable]$Notes, [string[]]$Names, [bool]$OldSettings)
    if (-not $Notes.Interrupted) { return @{ Step = 'none'; Id = '' } }
    $here = $Names -ccontains 'bede'
    if ($Notes.Begun) {
        $id = $Notes.Begun
        if (-not $Notes.NeverOpened) { return @{ Step = 'finish'; Id = $id } }
        if ($Names -ccontains ('bede_before_' + $id)) { return @{ Step = 'swap'; Id = $id } }
        if ($here) { return @{ Step = 'settings'; Id = $id } }
        return @{ Step = 'stuck'; Id = $id }
    }
    $aside = @($Names | Where-Object { $_ -cmatch '^bede_before_[0-9]{14}$' })
    if (-not $here) {
        if ($aside.Count -ne 1) { return @{ Step = 'stuck'; Id = '' } }
        return @{ Step = 'swap'; Id = $aside[0].Substring('bede_before_'.Length) }
    }
    if ($aside.Count -eq 0 -and $OldSettings) { return @{ Step = 'settings'; Id = '' } }
    return @{ Step = 'choose'; Id = '' }
}

function Set-FileAtomically {
    # All of it in place, or the old one untouched, even when the power goes.
    param([Parameter(Mandatory)][string]$Path, [byte[]]$Bytes)
    # Windows can fail half-way with no file under the name at all. With a name for
    # the old one it is put back here, or by Restore-MissingSettings.
    $new = $Path + '.new'
    $old = $Path + '.old'
    $had = Test-Path -LiteralPath $Path
    try {
        $stream = [System.IO.File]::Open($new, 'Create', 'Write', 'None')
        try { $stream.Write($Bytes, 0, $Bytes.Length); $stream.Flush($true) } finally { $stream.Dispose() }
        if ($had) {
            Remove-Item -LiteralPath $old -Force -ErrorAction SilentlyContinue
            [System.IO.File]::Replace($new, $Path, $old, $true)
            Remove-Item -LiteralPath $old -Force -ErrorAction SilentlyContinue
        } else { [System.IO.File]::Move($new, $Path) }
    } catch {
        if ($had -and -not (Test-Path -LiteralPath $Path)) {
            if (-not (Test-Path -LiteralPath $old)) { throw }  # the new one is all there is
            [System.IO.File]::Move($old, $Path)
        }
        Remove-Item -LiteralPath $new -Force -ErrorAction SilentlyContinue
        throw
    }
}
function Copy-FileAtomically([string]$From, [string]$To) { Set-FileAtomically $To ([System.IO.File]::ReadAllBytes($From)) }

function Restore-MissingSettings([string]$Folder) {
    # A restore cut off just as the settings were replaced can leave none in place.
    # Both files were whole by then. Resolve-CutOffRestore decides the rest.
    $envFile = Join-Path $Folder '.env'
    $notes = Get-RestoreNotes $Folder
    if ((Test-Path -LiteralPath $envFile) -or -not $notes.Interrupted) { return }
    foreach ($name in '.env.old', '.env.new') {
        $file = Join-Path $Folder $name
        if ((Test-Path -LiteralPath $file) -and (Get-Item -LiteralPath $file -Force).Length -gt 0) { [System.IO.File]::Move($file, $envFile); return }
    }
    if ($notes.NeverOpened) { Copy-FileAtomically (Join-Path $Folder ('.env.before-' + $notes.Begun)) $envFile }
}

# Do these settings belong to these records? RECORDS_SQL in scripts/snapshot/snapshot.sh.
$RecordsSql = @"
SELECT json_build_object(
  'config', (SELECT json_object_agg(key, encode(value, 'hex')) FROM encryption_config WHERE key IN ('device_salt', 'data_key')),
  'students', (SELECT json_agg(json_build_array(student_name, encode(config_enc, 'hex'))) FROM student_configs),
  'keys', (SELECT json_agg(json_build_array(student_name, encode(wrapped_key, 'hex'))) FROM student_keys))
"@
#endregion bede-logic

. (Join-Path $PSScriptRoot 'BedeEngine.ps1')

if (-not $Language) { $Language = Get-BedeLanguage -Culture (Get-UICulture).Name }
$T = $BedeText[$Language]

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()

$LogDir = Join-Path $env:LOCALAPPDATA 'Bede\logs'
$LogPath = Join-Path $LogDir 'bede-window.log'
$WizardName = 'bede-setup-wizard-run'
$script:Busy = $false
$script:Failed = $false
$script:CloseWhenDone = $false
$script:wizardOpened = $false
$script:nextLook = Get-Date

function Write-BedeLog([string]$Message) {
    New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
    Add-Content -LiteralPath $LogPath -Value ((Get-Date -Format s) + ' ' + $Message)
}

function Ask-YesNo([string]$Question) {
    $answer = [System.Windows.Forms.MessageBox]::Show($Question, $T.title, 'YesNo', 'Question', 'Button2')
    return $answer -eq [System.Windows.Forms.DialogResult]::Yes
}

function Show-BedeMessage([string]$Message) {
    [System.Windows.Forms.MessageBox]::Show($Message, $T.title) | Out-Null
}

# ── The window ───────────────────────────────────────────────────────────────
$form = New-Object System.Windows.Forms.Form
$form.Text = $T.title
$form.AutoScaleMode = 'Dpi'
$form.ClientSize = New-Object System.Drawing.Size(420, 480)
$form.StartPosition = 'CenterScreen'
$form.FormBorderStyle = 'FixedDialog'
$form.MaximizeBox = $false
$form.Font = New-Object System.Drawing.Font('Segoe UI', 11)
$icon = Join-Path $PSScriptRoot 'bede.ico'
if (Test-Path -LiteralPath $icon) { $form.Icon = New-Object System.Drawing.Icon($icon) }

$status = New-Object System.Windows.Forms.Label
$status.SetBounds(20, 16, 380, 80)
$status.Text = $T.welcome

$progress = New-Object System.Windows.Forms.ProgressBar
$progress.SetBounds(20, 100, 380, 12)
$progress.Style = 'Marquee'
$progress.Visible = $false

function New-BedeButton([string]$Text, [int]$Top) {
    $button = New-Object System.Windows.Forms.Button
    $button.Text = $Text
    $button.SetBounds(20, $Top, 380, 38)
    $form.Controls.Add($button)
    return $button
}

$form.Controls.Add($status)
$form.Controls.Add($progress)
$primaryButton = New-BedeButton $T.openBede 126
$helpButton = New-BedeButton $T.signInHelp 172
$backupButton = New-BedeButton $T.backUp 218
$restoreButton = New-BedeButton $T.restore 264
$closeButton = New-BedeButton $T.close 326
$backupLabel = New-Object System.Windows.Forms.Label
$backupLabel.SetBounds(20, 370, 380, 100)
$form.Controls.Add($backupLabel)
$form.AcceptButton = $primaryButton
$form.CancelButton = $closeButton

function Set-Status([string]$Text) {
    $status.Text = $Text
    [System.Windows.Forms.Application]::DoEvents()
}

function Invoke-Hidden {
    # Runs a program with no console, keeping the window responsive. Only the
    # error stream is logged: the output can carry a one-time sign-in link.
    # <Seconds> is the longest to wait, 0 for as long as it takes: only checks
    # and starting an engine have a limit, never setup, a backup or a restore.
    param([string]$Program, [string[]]$Arguments, [string]$Folder, [string]$Project, [scriptblock]$WhileRunning, [string]$InputText, [int]$Seconds = 0)
    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = $Program
    $info.Arguments = (@($Arguments | ForEach-Object { ConvertTo-BedeArgument $_ }) -join ' ')
    if ($Folder) { $info.WorkingDirectory = $Folder }
    if ($Project) { $info.EnvironmentVariables['COMPOSE_PROJECT_NAME'] = $Project }
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    if ($InputText) { $info.RedirectStandardInput = $true }
    $process = [System.Diagnostics.Process]::Start($info)
    if ($InputText) { $process.StandardInput.WriteLine($InputText); $process.StandardInput.Close() }
    $out = $process.StandardOutput.ReadToEndAsync()
    $err = $process.StandardError.ReadToEndAsync()
    $end = (Get-Date).AddSeconds($Seconds)
    while (-not $process.HasExited) {
        if ($Seconds -gt 0 -and (Get-Date) -ge $end) {
            try { $process.Kill() } catch { }
            Write-BedeLog ($Program + ' ' + $Arguments[0] + ' gave no answer in ' + $Seconds + ' seconds')
            return @{ Code = 124; Output = @() }
        }
        [System.Windows.Forms.Application]::DoEvents()
        if ($WhileRunning) { & $WhileRunning }
        Start-Sleep -Milliseconds 150
    }
    $process.WaitForExit()
    if ($process.ExitCode -ne 0) {
        Write-BedeLog ($Program + ' ' + $Arguments[0] + ' exited ' + $process.ExitCode + "`r`n" + $err.Result)
    }
    return @{ Code = $process.ExitCode; Output = @($out.Result -split "`r?`n") }
}

function Invoke-BedeCompose($Install, [string[]]$Arguments) {
    return Invoke-BedeDocker -Arguments ($Install.Compose + $Arguments) -Folder $Install.Folder -Project $Install.Project
}

function Invoke-BedeDocker {
    # On Bede's own engine, the only one it uses.
    param([string[]]$Arguments, [string]$Folder, [string]$Project, [scriptblock]$WhileRunning, [string]$InputText)
    return Invoke-Hidden -Program 'wsl.exe' -Arguments (Get-EngineArguments $Folder $Arguments) `
        -Project $Project -WhileRunning $WhileRunning -InputText $InputText
}

function Get-HomeDevices($Install) {
    # Which of this computer's addresses home devices may use: a source
    # install's home address, the one address a release was given, or none.
    if ($Install.Kind -eq 'source') { return 'auto' }
    $envPath = Join-Path $Install.Folder '.env'
    if (-not (Test-Path -LiteralPath $envPath)) { return '' }
    $lines = @(Get-Content -LiteralPath $envPath)
    if ($lines -cnotcontains 'BEDE_LAN_ENABLED=true') { return '' }
    $bind = @($lines | Where-Object { $_ -cmatch '^BEDE_LAN_BIND_IP=' })
    if ($bind.Count -ne 1) { return '' }
    return $bind[0].Substring(17).Trim()
}

function Start-Engine($Install) {
    Set-Status $T.startEngine
    $script:BedeEngineRunner = { param([string[]]$Arguments, [int]$Seconds = 0) Invoke-Hidden -Program 'wsl.exe' -Arguments $Arguments -Seconds $Seconds }
    $said = Start-BedeEngine -InstallFolder $Install.Folder -HomeDevices (Get-HomeDevices $Install)
    if ($said -eq 'ready') { return $true }
    Write-BedeLog ('engine: ' + $said)
    $script:Failed = $said -ne 'restart'
    Set-Status $T['engine_' + $said]
    return $false
}

function Wait-BedeHealthy {
    $deadline = (Get-Date).AddMinutes(3)
    while ((Get-Date) -lt $deadline) {
        $probe = Invoke-Hidden -Program 'curl.exe' -Arguments @('-skf', '--max-time', '5', 'https://localhost/api/health')
        if ($probe.Code -eq 0) { return $true }
        Start-Sleep -Seconds 2
        [System.Windows.Forms.Application]::DoEvents()
    }
    return $false
}

function Set-DatabaseNetwork($Install) {
    # A hosted database is outside this computer and needs a way out of
    # docker-compose.yml's `data` network. An older .env says nothing about it
    # (scripts/db_runtime_role_env.sh does the same on Mac and Linux).
    $envPath = Join-Path $Install.Folder '.env'
    if (-not (Test-Path -LiteralPath $envPath)) { return }
    $lines = @(Get-Content -LiteralPath $envPath)
    if (@($lines | Where-Object { $_ -cmatch '^BEDE_DATABASE_INTERNAL=' }).Count -gt 0) { return }
    if (@($lines | Where-Object { $_ -cmatch '^DATABASE_URL=.*@[^/?:]+\.[^/?:]+' }).Count -eq 0) { return }
    [System.IO.File]::AppendAllText($envPath, "`r`nBEDE_DATABASE_INTERNAL=false`r`n")
}

function Test-RestoreNeeded($Install) {
    # Never open Bede on what a cut-off restore left in place: work done there
    # would be set aside. $true when Bede must stay closed, and says why.
    if (-not (Get-RestoreNotes $Install.Folder).NeverOpened) { return $false }
    try { [System.IO.File]::Open((Join-Path $Install.Folder 'snapshot.lock'), 'OpenOrCreate', 'ReadWrite', 'None').Dispose() }
    catch { Set-Status $T.otherRun; return $true }
    # Docker starts by itself whatever was running before the power went.
    Invoke-BedeCompose $Install @('stop', 'caddy', 'ui', 'api') | Out-Null
    Set-Status $T.undo
    $script:Failed = $true
    return $true
}

function Start-Bede($Install) {
    Set-DatabaseNetwork $Install
    if (-not (Start-Engine $Install)) { return $false }
    if (Test-RestoreNeeded $Install) { return $false }
    Set-Status $T.starting
    $up = @('up', '-d')
    if ($Install.Kind -eq 'release') { $up += @('--no-build', '--pull', 'never') }
    if ((Invoke-BedeCompose $Install $up).Code -ne 0 -or -not (Wait-BedeHealthy)) {
        Set-Status $T.notStarted
        return $false
    }
    Set-Status $T.ready
    return $true
}

function Open-SignInHelp {
    param($Install, [switch]$FirstTime)
    if (-not $FirstTime -and -not (Ask-YesNo $T.areYouAdult)) { Set-Status $T.nothingDone; return }
    if (-not (Start-Engine $Install)) { return }
    if (Test-RestoreNeeded $Install) { return }
    $command = @('exec', '-T', 'api', 'python', '-m', 'scripts.adult_enrol_link')
    if ($FirstTime) { $command += '--if-needed' }
    $result = Invoke-BedeCompose $Install $command
    if ($result.Code -ne 0) {
        # Bede was not running: start it rather than asking the person to.
        if (-not (Start-Bede $Install)) { return }
        $result = Invoke-BedeCompose $Install $command
        if ($result.Code -ne 0) { Set-Status $T.notStarted; return }
    }
    $link = Get-EnrolLink -Output $result.Output
    if (-not $link) { Set-Status $T.alreadySet; return }
    Set-Status $T.opening
    Start-Process $link
}

function Invoke-ChildScript([string]$Script, [string[]]$Arguments, [scriptblock]$WhileRunning) {
    $all = @('-NoLogo', '-NoProfile', '-STA', '-ExecutionPolicy', 'Bypass', '-File', $Script) + $Arguments
    return Invoke-Hidden -Program 'powershell.exe' -Arguments $all -Folder $PSScriptRoot -WhileRunning $WhileRunning
}

function Watch-Wizard {
    # Opens the setup page once it answers, and says when it has finished.
    if ((Get-Date) -lt $script:nextLook) { return }
    $script:nextLook = (Get-Date).AddSeconds(1)
    & curl.exe -sf --max-time 1 -o NUL 'http://127.0.0.1:8765/' 2>$null
    if ($LASTEXITCODE -eq 0) {
        if ($script:wizardOpened) { return }
        $script:wizardOpened = $true
        Set-Status $T.browser
        Start-Process 'http://127.0.0.1:8765/'
    } elseif ($script:wizardOpened -and $status.Text -eq $T.browser) {
        Set-Status $T.starting
    }
}

function Stop-Wizard {
    # The browser questions can be abandoned; nothing else is interrupted.
    # $true when the setup page was running and has been stopped.
    try {
        $running = Invoke-BedeDocker -Arguments @('ps', '-q', '--filter', ('name=' + $WizardName))
        if ($running.Code -ne 0 -or -not ($running.Output -join '').Trim()) { return $false }
        return (Invoke-BedeDocker -Arguments @('rm', '-f', $WizardName)).Code -eq 0
    } catch { Write-BedeLog ($_ | Out-String); return $false }
}

# ── Full snapshot and restore (the Mac/Linux twin is scripts/snapshot/snapshot.sh) ──
function Invoke-Step($Install, [string[]]$Arguments) {
    if ((Invoke-BedeCompose $Install $Arguments).Code -ne 0) { throw ('A step did not work: ' + ($Arguments[0..1] -join ' ')) }
}

function Get-SnapshotState($Install, [string]$Key) {
    $file = Join-Path $Install.Folder 'snapshot-status'
    if (-not (Test-Path -LiteralPath $file)) { return '' }
    $line = @(Get-Content -LiteralPath $file -Encoding UTF8 | Where-Object { $_.StartsWith($Key + '=') })
    if ($line.Count -eq 0) { return '' }
    return $line[-1].Substring($Key.Length + 1)
}

function Set-SnapshotState($Install, [string]$Key, [string]$Value) {
    # An empty value forgets the key.
    $file = Join-Path $Install.Folder 'snapshot-status'
    $lines = @()
    if (Test-Path -LiteralPath $file) { $lines = @(Get-Content -LiteralPath $file -Encoding UTF8 | Where-Object { -not $_.StartsWith($Key + '=') }) }
    if ($Value) { $lines += ($Key + '=' + $Value) }
    Set-Content -LiteralPath $file -Value $lines -Encoding UTF8
}

function Get-BackupStatus($Install) {
    # Reads files only, and never calls a file check a tested restore.
    if (-not $Install -or -not (Test-Path -LiteralPath (Join-Path $Install.Folder '.env'))) { return '' }
    $lines = @()
    $marker = Join-Path $Install.Folder 'snapshot-interrupted'
    if (Test-Path -LiteralPath $marker) { $lines += $T.interrupted; $lines += (Get-Content -LiteralPath $marker -TotalCount 1) }
    $last = Get-SnapshotState $Install 'last_ok'
    if (-not $last) { $lines += $T.stNever }
    else {
        $lines += ($T.stLast + ': ' + $last + ' ' + $T.stNote)
        $file = Get-SnapshotState $Install 'last_file'
        if ($file) { $lines += ($T.stWhere + ': ' + (Get-PlaceName (Split-Path -Parent $file))) }
        if (-not $file -or -not (Test-Path -LiteralPath $file)) { $lines += $T.stAway }
    }
    $failed = Get-SnapshotState $Install 'last_failed'
    if ($failed) { $lines += ($T.stFailed + ': ' + $failed) }
    $confirmed = Get-SnapshotState $Install 'code_confirmed'
    $kitId = Get-SnapshotState $Install 'kit_id'
    if ($kitId -and $confirmed) { $lines += ($T.stKit + ' (' + $kitId + '): ' + $confirmed.Split(' ')[-1]) } else { $lines += $T.stNoKit }
    $restored = Get-SnapshotState $Install 'restored'
    if ($restored) { $lines += ($T.stRestored + ': ' + $restored) }
    return $lines -join "`r`n"
}

function Get-PlaceName([string]$Folder) {
    $leaf = Split-Path -Leaf $Folder
    if ($leaf) { return $leaf }
    return $Folder
}
function Get-Now { return (Get-Date -Format 'yyyy-MM-dd HH:mm') }
function Set-CodeConfirmed($Install) {
    Set-SnapshotState $Install 'code_confirmed' ('{0} {1}' -f [DateTimeOffset]::UtcNow.ToUnixTimeSeconds(), (Get-Date -Format 'yyyy-MM-dd'))
}

function Start-Database($Install) {
    $up = @('up', '-d')
    if ($Install.Kind -eq 'release') { $up += @('--no-build', '--pull', 'never') }
    Invoke-Step $Install ($up + 'db')
    $deadline = (Get-Date).AddMinutes(2)
    while ((Invoke-BedeCompose $Install @('exec', '-T', 'db', 'pg_isready', '-U', 'sage', '-d', 'postgres')).Code -ne 0) {
        if ((Get-Date) -gt $deadline) { throw 'The database did not start.' }
        Start-Sleep -Seconds 2
    }
}

function Wait-BedeAnswer($Install) {
    # Ready means Bede answers with its database and its key.
    $probe = "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=5)"
    $deadline = (Get-Date).AddMinutes(3)
    while ((Invoke-BedeCompose $Install @('exec', '-T', 'api', 'python', '-c', $probe)).Code -ne 0) {
        if ((Get-Date) -gt $deadline) { throw 'Bede did not answer.' }
        Start-Sleep -Seconds 2
    }
}

function Invoke-SnapshotTool($Install, [string]$Work, [string[]]$Arguments) {
    # Encryption runs inside the Bede API image, seeing only the work folder.
    $tool = Join-Path $PSScriptRoot 'bede_snapshot.py'
    if (-not (Test-Path -LiteralPath $tool)) { $tool = Join-Path $Install.Folder 'scripts\snapshot\bede_snapshot.py' }
    Copy-Item -LiteralPath $tool -Destination (Join-Path $Work 'bede_snapshot.py') -Force
    # Docker copies files in and out here as root, and only their owner may read
    # the certificates among them.
    return Invoke-BedeCompose $Install (@('run', '--rm', '--no-deps', '-T', '--user', '0:0', '-e', 'BEDE_SNAPSHOT_CODE',
        '-v', ($Work + ':/work'), '--entrypoint', 'python', 'api', '/work/bede_snapshot.py') + $Arguments)
}

function Get-CodePublicKey($Install, [string]$Work, [string]$Code) {
    $env:BEDE_SNAPSHOT_CODE = $Code
    try { $result = Invoke-SnapshotTool $Install $Work @('public') }
    finally { $env:BEDE_SNAPSHOT_CODE = $null }
    $keys = @($result.Output | Where-Object { $_ -cmatch '^[0-9a-f]{64}$' })
    if ($result.Code -ne 0 -or $keys.Count -eq 0) { return '' }
    return $keys[-1]
}

function Invoke-KitState($Install, [string]$Command, [string]$InputText) {
    # The Recovery Kit's record lives in Bede's database.
    $arguments = $Install.Compose + @('run', '--rm', '--no-deps', '-T', '--entrypoint', 'python', 'api', '-m', 'scripts.kit_state', $Command)
    $result = Invoke-BedeDocker -Arguments $arguments -Folder $Install.Folder -Project $Install.Project -InputText $InputText
    if ($result.Code -ne 0) { throw 'The Recovery Kit record could not be read or kept.' }
    return "$(@($result.Output | Where-Object { $_.Trim() }) | Select-Object -Last 1)".Trim()
}

function Get-KitPublic([string]$Said) {
    # "<public key> <Kit ID>" for a Kit that can seal backups.
    if ($Said -cmatch '^([0-9a-f]{64}) ([0-9A-F]{6})$') { return @{ Public = $Matches[1]; Id = $Matches[2] } }
    return $null
}

function Test-Passwordless($Install) {
    return @(Get-Content -LiteralPath (Join-Path $Install.Folder '.env') | Where-Object { $_ -ceq 'BEDE_PASSWORDLESS_SETUP=true' }).Count -gt 0
}

function Confirm-RecoveryKit($Install, [string]$Work, [string]$KeyFile) {
    # Every 90 days, or when the Kit is new to this computer.
    $confirmed = (Get-SnapshotState $Install 'code_confirmed').Split(' ')[0]
    if ($confirmed -and ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds() - [long]$confirmed) -le 90 * 86400) { return }
    $typed = Read-Answer $T.kitCheck
    if ($typed -and (Get-CodePublicKey $Install $Work $typed) -ceq (Get-Content -LiteralPath $KeyFile -Raw).Trim()) {
        Set-CodeConfirmed $Install
    } else {
        Set-SnapshotState $Install 'code_confirmed' ''
        [System.Windows.Forms.MessageBox]::Show($T.kitMissing, $T.title) | Out-Null
    }
}

function Get-Summary($Install, [string]$Work, [string]$Folder) {
    $result = Invoke-SnapshotTool $Install $Work @('summary', ('/work/' + $Folder))
    if ($result.Code -ne 0) { throw 'The records could not be counted.' }
    $values = @{ made = ''; release = ''; children = ''; records = '' }
    foreach ($line in $result.Output) { if ($line -match '^([a-z]+)=(.*)$') { $values[$Matches[1]] = $Matches[2] } }
    return $values
}

function Format-Counts($Summary) { return ('{0} {1}, {2} {3}' -f $Summary.children, $T.sumChildren, $Summary.records, $T.sumRecords) }

function Save-Database($Install, [string]$Folder) {
    try {
        # Never /tmp: it is memory in a read-only container, where docker cp cannot reach.
        Invoke-Step $Install @('exec', '-T', 'db', 'pg_dump', '-U', 'sage', '-d', 'bede', '-f', '/var/lib/postgresql/data/bede-snapshot.sql')
        Invoke-Step $Install @('cp', 'db:/var/lib/postgresql/data/bede-snapshot.sql', (Join-Path $Folder 'db.sql'))
    } finally {
        Invoke-BedeCompose $Install @('exec', '-T', 'db', 'rm', '-f', '/var/lib/postgresql/data/bede-snapshot.sql') | Out-Null
    }
}

function Save-Gathered($Install, [string]$Folder) {
    # A readable copy of what is here now. Reads only.
    if (Test-Path -LiteralPath $Folder) { Remove-Item -LiteralPath $Folder -Recurse -Force }
    New-Item -ItemType Directory -Force -Path (Join-Path $Folder 'caddy') | Out-Null
    Start-Database $Install
    Save-Database $Install $Folder
    Copy-Item -LiteralPath (Join-Path $Install.Folder '.env') -Destination (Join-Path $Folder 'env')
    $release = Join-Path $Install.Folder 'RELEASE'
    if (Test-Path -LiteralPath $release) { Copy-Item -LiteralPath $release -Destination (Join-Path $Folder 'release') }
    Set-Content -LiteralPath (Join-Path $Folder 'made') -Value (Get-Now) -Encoding Ascii
    # The local certificate authority, so tablets keep trusting this Bede.
    Invoke-BedeCompose $Install @('cp', 'caddy:/data/.', (Join-Path $Folder 'caddy')) | Out-Null
}

function Protect-Snapshot($Install, [string]$Work, [string]$Folder, [string]$Destination, [string]$PublicKey) {
    $sealed = Invoke-SnapshotTool $Install $Work @('seal', ('/work/' + $Folder), '/work/out.bedesnapshot', $PublicKey)
    if ($sealed.Code -ne 0) { throw 'The backup could not be sealed.' }
    $made = Join-Path $Work 'out.bedesnapshot'
    Copy-Item -LiteralPath $made -Destination $Destination
    if ((Get-FileHash -LiteralPath $made).Hash -ne (Get-FileHash -LiteralPath $Destination).Hash) {
        Remove-Item -LiteralPath $Destination -ErrorAction SilentlyContinue
        throw 'The backup drive did not keep the file correctly.'
    }
    Remove-Item -LiteralPath $made -Force
}

function New-SnapshotName([string]$Prefix, [string]$KitId) {
    $name = $Prefix + (Get-Date -Format 'yyyyMMdd-HHmmss')
    if ($KitId) { $name += '-kit-' + $KitId }
    return $name + '.bedesnapshot'
}

function Test-LocalData($Install) {
    $profiles = @(Get-Content -LiteralPath (Join-Path $Install.Folder '.env') | Where-Object { $_ -match '^COMPOSE_PROFILES=.*local-db' })
    return $profiles.Count -gt 0
}

function Read-Answer([string]$Question) {
    Add-Type -AssemblyName Microsoft.VisualBasic
    return [Microsoft.VisualBasic.Interaction]::InputBox($Question, $T.title)
}

function Invoke-Snapshot {
    param($Install, [switch]$Restore)
    if ($Restore) { Restore-MissingSettings $Install.Folder }
    if (-not (Test-Path -LiteralPath (Join-Path $Install.Folder '.env'))) { Set-Status $T.notInstalled; return }
    if (-not (Test-LocalData $Install)) { Set-Status $T.remoteData; return }
    if (-not (Start-Engine $Install)) { return }
    # One at a time: two runs would delete each other's work.
    try { $lock = [System.IO.File]::Open((Join-Path $Install.Folder 'snapshot.lock'), 'OpenOrCreate', 'ReadWrite', 'None') }
    catch { Set-Status $T.otherRun; return }
    $work = Join-Path $Install.Folder 'snapshot-work'
    try {
        # An older Bede kept the settings of a restore that was cut off only here.
        $old = Join-Path $work 'env.before'
        $aside = Join-Path $Install.Folder '.env.before-old'
        if ((Get-RestoreNotes $Install.Folder).Interrupted -and (Test-Path -LiteralPath $old) -and
            (Get-Item -LiteralPath $old -Force).Length -gt 0 -and -not (Test-Path -LiteralPath $aside)) { Copy-FileAtomically $old $aside }
        if (Test-Path -LiteralPath $work) { Remove-Item -LiteralPath $work -Recurse -Force }
        New-Item -ItemType Directory -Force -Path $work | Out-Null
        if (-not $Restore) { Backup-Snapshot $Install $work }
        elseif (Resolve-CutOffRestore $Install $work) {
            # The settings that were put back decide the private-network files to use.
            Restore-Snapshot (Get-BedeInstall -Folder $Install.Folder) $work
        }
    } finally {
        $env:BEDE_SNAPSHOT_CODE = $null
        Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
        $lock.Dispose()
    }
}

function Backup-Snapshot($Install, [string]$Work) {
    $marker = Join-Path $Install.Folder 'snapshot-interrupted'
    if (Test-Path -LiteralPath $marker) { Set-Status ($T.interrupted + "`r`n" + (Get-Content -LiteralPath $marker -TotalCount 1)); $script:Failed = $true; return }
    try {
        $keyFile = Join-Path $Install.Folder 'snapshot-key.pub'
        Start-Database $Install
        $said = Invoke-KitState $Install 'public'
        $kit = Get-KitPublic $said
        $oldKey = ''
        if (Test-Path -LiteralPath $keyFile) { $oldKey = "$(Get-Content -LiteralPath $keyFile -TotalCount 1)".Trim() }
        $hadKit = Get-SnapshotState $Install 'kit_id'
        if (-not $kit) {
            # Without a Kit there is nothing to seal to: no second secret is made.
            $message = $T.kitFirst
            if (-not $said -and -not (Test-Passwordless $Install)) { $message += ' ' + $T.kitPassword }
            if ($oldKey -and -not $hadKit) { $message += "`r`n`r`n" + $T.kitKeepOld }
            [System.Windows.Forms.MessageBox]::Show($message, $T.title) | Out-Null
            Set-Status $message
            $script:Failed = $true
            return
        }
        $kitId = $kit.Id
        if ($oldKey -cne $kit.Public) {
            Set-Content -LiteralPath $keyFile -Value $kit.Public -Encoding Ascii
            Set-SnapshotState $Install 'code_confirmed' ''
            if ($oldKey -and -not $hadKit) { [System.Windows.Forms.MessageBox]::Show(($T.kitMoved + ' ' + $kitId), $T.title) | Out-Null }
        }
        Set-SnapshotState $Install 'kit_id' $kitId
        Confirm-RecoveryKit $Install $Work $keyFile
        $folderFile = Join-Path $Install.Folder 'snapshot-folder'
        $target = ''
        if (Test-Path -LiteralPath $folderFile) { $target = (Get-Content -LiteralPath $folderFile -Raw -Encoding UTF8).Trim() }
        if ($target -and -not (Test-Path -LiteralPath $target)) {
            if (-not (Ask-YesNo (($T.connect -f (Get-PlaceName $target)) + "`r`n`r`n" + $T.elsewhere))) { Set-Status ($T.connect -f (Get-PlaceName $target)); $script:Failed = $true; return }
            $target = ''
        }
        if (-not $target) {
            $dialog = New-Object System.Windows.Forms.FolderBrowserDialog
            $dialog.Description = $T.chooseFolder
            if ($dialog.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { Set-Status $T.nothingDone; return }
            $target = $dialog.SelectedPath
            Set-Content -LiteralPath $folderFile -Value $target -Encoding UTF8
        }
        $file = Join-Path $target (New-SnapshotName 'bede-' $kitId)
        Set-Status $T.saving
        Save-Gathered $Install (Join-Path $Work 'in')
        Protect-Snapshot $Install $Work 'in' $file (Get-Content -LiteralPath $keyFile -Raw).Trim()
        Set-SnapshotState $Install 'last_ok' (Get-Now)
        Set-SnapshotState $Install 'last_file' $file
        Set-SnapshotState $Install 'last_failed' ''
        Set-Status (($T.saved -f (Get-PlaceName $target)) + "`r`n" + $file)
    } catch {
        Write-BedeLog ($_ | Out-String)
        Set-SnapshotState $Install 'last_failed' (Get-Now)
        Set-Status ($T.backupFailed + "`r`n" + $LogPath)
        $script:Failed = $true
    }
}

function Test-Database($Install, [string]$Name) {
    $result = Invoke-BedeCompose $Install @('exec', '-T', 'db', 'psql', '-X', '-q', '-U', 'sage', '-d', 'postgres', '-tAc',
        "SELECT 1 FROM pg_database WHERE datname='$Name'")
    return @($result.Output | Where-Object { $_.Trim() -eq '1' }).Count -gt 0
}

function Invoke-Sql($Install, [string]$Sql) {
    Invoke-Step $Install @('exec', '-T', 'db', 'psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-U', 'sage', '-d', 'postgres', '-c', $Sql)
}

function Set-DatabasePassword($Install, [string]$Work) {
    # The database owner's password must match the settings file in use.
    $line = @(Get-Content -LiteralPath (Join-Path $Install.Folder '.env') | Where-Object { $_ -cmatch '^POSTGRES_PASSWORD=[A-Za-z0-9._~-]+$' })
    if ($line.Count -eq 0) { return }
    $role = Join-Path $Work 'role.sql'
    Set-Content -LiteralPath $role -Value ("ALTER ROLE sage PASSWORD '" + $line[-1].Substring('POSTGRES_PASSWORD='.Length) + "';") -Encoding Ascii
    Invoke-Step $Install @('cp', $role, 'db:/var/lib/postgresql/data/bede-role.sql')
    Invoke-Step $Install @('exec', '-T', 'db', 'psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-U', 'sage', '-d', 'postgres', '-f', '/var/lib/postgresql/data/bede-role.sql')
    Invoke-Step $Install @('exec', '-T', 'db', 'rm', '-f', '/var/lib/postgresql/data/bede-role.sql')
}

function Start-Restored($Install, [string]$Caddy) {
    $up = @('up', '-d')
    if ($Install.Kind -eq 'release') { $up += @('--no-build', '--pull', 'never') }
    Invoke-Step $Install @('run', '--rm', '-T', 'migrate')
    if ((Test-Path -LiteralPath $Caddy) -and @(Get-ChildItem -LiteralPath $Caddy).Count -gt 0) {
        Invoke-Step $Install ($up + @('--no-deps', 'caddy'))
        Invoke-Step $Install @('cp', ($Caddy + '\.'), 'caddy:/data')
        # The web server may read only its own files.
        Invoke-Step $Install @('run', '--rm', '-T', '--no-deps', '--cap-add', 'CHOWN', '--cap-add', 'DAC_OVERRIDE', '--entrypoint', 'chown', 'caddy', '-R', '0:0', '/data')
        Invoke-Step $Install @('restart', 'caddy')
    }
    Invoke-Step $Install $up
    Wait-BedeAnswer $Install
}

function Get-DatabaseNames($Install) {
    $result = Invoke-BedeCompose $Install @('exec', '-T', 'db', 'psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-U', 'sage', '-d', 'postgres', '-tAc',
        'SELECT datname FROM pg_database')
    $names = @($result.Output | ForEach-Object { $_.Trim() } | Where-Object { $_ })
    if ($result.Code -ne 0 -or $names.Count -eq 0) { throw 'The database could not be asked what it holds.' }
    return $names
}

function Get-SettingsFit($Install, [string]$Work) {
    # Do the settings in place open the records in place? fits, password, other,
    # empty or refused (scripts/settings_fit.py); '' when that is not known.
    $ask = @('exec', '-T', 'db', 'psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-U', 'sage', '-d', 'bede', '-tAc')
    $tables = Invoke-BedeCompose $Install ($ask + "SELECT count(*) FROM pg_tables WHERE schemaname = 'public'")
    if ($tables.Code -ne 0) { return '' }
    if (@($tables.Output | Where-Object { $_.Trim() -eq '0' }).Count -gt 0) { return 'empty' }
    # Written inside the container and copied out: a name passed through this
    # window's own text would lose its accents.
    try {
        if ((Invoke-BedeCompose $Install ($ask + @(($RecordsSql -replace '\s+', ' '), '-o', '/var/lib/postgresql/data/bede-records.json'))).Code -ne 0) { return '' }
        if ((Invoke-BedeCompose $Install @('cp', 'db:/var/lib/postgresql/data/bede-records.json', (Join-Path $Work 'records.json'))).Code -ne 0) { return '' }
    } finally { Invoke-BedeCompose $Install @('exec', '-T', 'db', 'rm', '-f', '/var/lib/postgresql/data/bede-records.json') | Out-Null }
    Copy-Item -LiteralPath (Join-Path $Install.Folder '.env') -Destination (Join-Path $Work 'undone.env')
    $said = Invoke-BedeCompose $Install @('run', '--rm', '--no-deps', '-T', '--user', '0:0', '-v', ($Work + ':/work'), '--entrypoint', 'python', 'api',
        '-m', 'scripts.settings_fit', '/work/undone.env', '/work/records.json')
    if ($said.Code -ne 0) { return '' }
    return "$(@($said.Output | Where-Object { $_.Trim() }) | Select-Object -Last 1)".Trim()
}

function Remove-OlderSettings($Install) {
    # What an older Bede left opens records it may also have set aside: kept while any are.
    try {
        if (@(Get-DatabaseNames $Install | Where-Object { $_ -cmatch '^bede_before_[0-9]{14}$' }).Count -eq 0) {
            Remove-Item -LiteralPath (Join-Path $Install.Folder '.env.before-old') -Force -ErrorAction SilentlyContinue
        }
    } catch { Write-BedeLog ($_ | Out-String) }
}

function Undo-CutOffRestore($Install, [string]$Work, [string]$Id, [bool]$Swap) {
    # Everything as it was before that restore. $true when records that somebody
    # could have worked in were set aside under another name.
    $envFile = Join-Path $Install.Folder '.env'
    $old = Join-Path $Install.Folder '.env.before-old'
    if (-not $Id) { $Id = Get-Date -Format 'yyyyMMddHHmmss' }
    $settings = Join-Path $Install.Folder ('.env.before-' + $Id)
    if (-not (Test-Path -LiteralPath $settings)) {
        # An older Bede: its own copy, or else the settings in place, tried below.
        if (Test-Path -LiteralPath $old) { Copy-FileAtomically $old $settings } else { Copy-FileAtomically $envFile $settings }
    }
    if ($Swap) {
        Invoke-Step $Install @('down', '--remove-orphans')
        Start-Database $Install
        if (Test-Database $Install 'bede') { Invoke-Sql $Install "ALTER DATABASE bede RENAME TO bede_kept_$Id" }
        Invoke-Sql $Install "ALTER DATABASE bede_before_$Id RENAME TO bede"
    }
    # The settings of what is set aside: nothing else would open it.
    $replaced = Join-Path $Install.Folder ('.env.replaced-' + $Id)
    if ((Get-FileHash -LiteralPath $envFile).Hash -ne (Get-FileHash -LiteralPath $settings).Hash -and
        -not (Test-Path -LiteralPath $replaced)) { Copy-FileAtomically $envFile $replaced }
    Copy-FileAtomically $settings $envFile
    $Install = Get-BedeInstall -Folder $Install.Folder
    Start-Database $Install
    Set-DatabasePassword $Install $Work
    Invoke-Step $Install @('run', '--rm', '-T', 'migrate')
    if (@('fits', 'empty') -cnotcontains (Get-SettingsFit $Install $Work)) { throw 'The settings put back do not open the records.' }
    Invoke-BedeCompose $Install @('exec', '-T', 'db', 'psql', '-X', '-q', '-U', 'sage', '-d', 'postgres', '-c', "DROP DATABASE IF EXISTS bede_incoming_$Id") | Out-Null
    $kept = Test-Database $Install "bede_kept_$Id"
    Remove-OlderSettings $Install
    Start-Services $Install | Out-Null
    # The marker first: without it nothing says a restore was cut off.
    Remove-Item -LiteralPath (Join-Path $Install.Folder 'snapshot-interrupted') -Force
    Remove-Item -LiteralPath $settings -Force -ErrorAction SilentlyContinue
    return $kept
}

function Start-Services($Install) {
    $up = @('up', '-d')
    if ($Install.Kind -eq 'release') { $up += @('--no-build', '--pull', 'never') }
    return Invoke-BedeCompose $Install $up
}

function Complete-OpenedRestore($Install, [hashtable]$Notes) {
    # snapshot-interrupted may name the copy an earlier restore made. Only this
    # one's own copy holds what this one set aside.
    $id = $Notes.Begun
    $copy = $Notes.Copy
    $marker = Join-Path $Install.Folder 'snapshot-interrupted'
    $earlier = "$(Get-Content -LiteralPath $marker -TotalCount 1 -Encoding UTF8)".Trim()
    Start-Database $Install
    if ((Start-Services $Install).Code -ne 0) { throw 'Bede did not start.' }
    Wait-BedeAnswer $Install
    $message = $T.finished
    $saved = Test-BackupFile $copy
    if ($saved) {
        Invoke-Sql $Install "DROP DATABASE IF EXISTS bede_before_$id"
        $message += "`r`n`r`n" + $T.keptThen + ":`r`n" + $copy
    }
    if ($earlier -cne $copy -and (Test-BackupFile $earlier)) { $message += "`r`n`r`n" + $T.earlier + "`r`n" + $earlier }
    Remove-Item -LiteralPath $marker -Force
    Remove-Item -LiteralPath (Join-Path $Install.Folder 'snapshot-opened') -Force
    if ($saved) { Remove-Item -LiteralPath (Join-Path $Install.Folder ('.env.before-' + $id)) -Force }
    Show-BedeMessage $message
}

function Test-BackupFile([string]$File) {
    return $File -like '*.bedesnapshot' -and (Test-Path -LiteralPath $File) -and (Get-Item -LiteralPath $File).Length -gt 0
}

function Resolve-CutOffRestore($Install, [string]$Work) {
    # Before anything else is restored. $false: stop here, with nothing deleted.
    $notes = Get-RestoreNotes $Install.Folder
    if (-not $notes.Interrupted) { return $true }
    Set-Status $T.restoring
    if ($notes.Begun -and -not $notes.NeverOpened) {
        # Bede may not start on these records: choosing a backup is the way on.
        try { Complete-OpenedRestore $Install $notes } catch { Write-BedeLog ($_ | Out-String) }
        return $true
    }
    try {
        Start-Database $Install
        $old = Test-Path -LiteralPath (Join-Path $Install.Folder '.env.before-old')
        $next = Get-CutOffStep -Notes $notes -Names (Get-DatabaseNames $Install) -OldSettings $old
        if ($next.Step -eq 'choose') { return $true }
        if ($next.Step -eq 'stuck') { throw 'The records are not where they should be.' }
        $message = $T.undone
        if (Undo-CutOffRestore $Install $Work $next.Id ($next.Step -eq 'swap')) { $message += "`r`n`r`n" + $T.undoneKept }
        Show-BedeMessage $message
        return $true
    } catch {
        Write-BedeLog ($_ | Out-String)
        Set-Status ($T.undoFailed + "`r`n" + $LogPath)
        Show-BedeMessage ($T.undoFailed + "`r`n" + $LogPath)
        $script:Failed = $true
        return $false
    }
}

function Restore-Snapshot($Install, [string]$Work) {
    $dialog = New-Object System.Windows.Forms.OpenFileDialog
    $dialog.Title = $T.pickFile
    $dialog.Filter = 'Bede (*.bedesnapshot)|*.bedesnapshot'
    if ($dialog.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { Set-Status $T.nothingDone; return }
    $ask = $T.codeAsk
    if ((Split-Path -Leaf $dialog.FileName) -cmatch '-kit-([0-9A-F]{6})') { $ask += "`r`n" + $T.kitOpens + ' ' + $Matches[1] + '.' }
    $code = Read-Answer $ask
    if (-not $code) { Set-Status $T.nothingDone; return }
    Copy-Item -LiteralPath $dialog.FileName -Destination (Join-Path $Work 'chosen.bedesnapshot')
    # Nothing on this computer changes until the whole file has opened.
    $env:BEDE_SNAPSHOT_CODE = $code
    $opened = Invoke-SnapshotTool $Install $Work @('open', '/work/chosen.bedesnapshot', '/work/restore')
    $env:BEDE_SNAPSHOT_CODE = $null
    if ($opened.Code -ne 0) { Set-Status $T.wrongCode; return }
    $public = Get-CodePublicKey $Install $Work $code
    $new = Join-Path $Work 'restore'
    # A computer that already has a restore code keeps it: restoring an older
    # backup must never change which code opens the backups made from now on.
    $keyFile = Join-Path $Install.Folder 'snapshot-key.pub'
    $ownKey = ''
    if (Test-Path -LiteralPath $keyFile) { $ownKey = "$(Get-Content -LiteralPath $keyFile -TotalCount 1)".Trim() }
    $newEnv = Join-Path $new 'env'
    $database = Join-Path $new 'db.sql'
    if (-not $public -or -not (Test-Path -LiteralPath $newEnv) -or -not (Test-Path -LiteralPath $database)) { Set-Status $T.wrongCode; return }

    # The summary: what is in the file, and what would be replaced.
    $before = Join-Path $Work 'before'
    $haveBefore = $true
    try { Save-Gathered $Install $before } catch { Write-BedeLog ($_ | Out-String); $haveBefore = $false }
    # This computer's Kit, to be carried into the restored data.
    # If it cannot be read, or this computer had one that is gone and the backup
    # was not made with it, stop: nothing may quietly take its place.
    try { $ownKit = Invoke-KitState $Install 'export' }
    catch { Write-BedeLog ($_ | Out-String); Set-Status ($T.kitUnread + "`r`n" + $LogPath); $script:Failed = $true; return }
    $hadKit = Get-SnapshotState $Install 'kit_id'
    # Whether sign-in was ever set up is read from the records themselves, not from the Kit
    # record or this folder's notes, so a missing or damaged Kit record is never taken for a fresh install.
    try { $setUp = Invoke-KitState $Install 'set_up' }
    catch { Write-BedeLog ($_ | Out-String); Set-Status ($T.kitUnread + "`r`n" + $LogPath); $script:Failed = $true; return }
    if ($setUp -and -not $hadKit) { $hadKit = '-' }
    if (-not $ownKit -and $hadKit -and $public -cne $ownKey) { Set-Status ($T.kitLost + ' ' + ($hadKit -replace '^-$', '')); $script:Failed = $true; return }
    $inFile = Get-Summary $Install $Work 'restore'
    $nowLine = $T.unknown
    if ($haveBefore) { $nowLine = Format-Counts (Get-Summary $Install $Work 'before') }
    $made = $inFile.made
    $release = Join-Path $Install.Folder 'RELEASE'
    $newRelease = Join-Path $new 'release'
    if ((Test-Path -LiteralPath $release) -and (Test-Path -LiteralPath $newRelease) -and
        (Get-FileHash -LiteralPath $release).Hash -ne (Get-FileHash -LiteralPath $newRelease).Hash) { $made += ' (' + $T.sumOther + ')' }
    $question = @(($T.sumMade + ': ' + $made), ($T.sumFile + ': ' + (Format-Counts $inFile)), ($T.sumNow + ': ' + $nowLine), '', $T.replaceAsk) -join "`r`n"
    if (-not (Ask-YesNo $question)) { Set-Status $T.nothingDone; return }
    Set-Status $T.restoring
    # Bede was open until now: close it, and take in what was saved since the copy.
    # Every way out before the swap starts it again.
    try { Invoke-Step $Install @('stop', 'caddy', 'ui', 'api') }
    catch {
        Write-BedeLog ($_ | Out-String)
        Start-Services $Install | Out-Null
        Set-Status ($T.unchanged + "`r`n" + $LogPath)
        $script:Failed = $true
        return
    }
    if ($haveBefore) { try { Save-Database $Install $before } catch { Write-BedeLog ($_ | Out-String); $haveBefore = $false } }

    $safety = ''
    if ($haveBefore) {
        $kept = Join-Path $Install.Folder (New-SnapshotName 'before-restore-')
        try { Protect-Snapshot $Install $Work 'before' $kept $public; $safety = $kept } catch { Write-BedeLog ($_ | Out-String) }
    }
    if (-not $safety -and -not (Ask-YesNo $T.noSafety)) { Start-Services $Install | Out-Null; Set-Status $T.nothingDone; return }

    $id = Get-Date -Format 'yyyyMMddHHmmss'
    $incoming = "bede_incoming_$id"
    $previous = "bede_before_$id"
    $envFile = Join-Path $Install.Folder '.env'
    $envBefore = Join-Path $Install.Folder ('.env.before-' + $id)
    $opened = Join-Path $Install.Folder 'snapshot-opened'
    # An earlier restore that Bede was opened on, and that is still to be finished:
    # this one writes its own number over it, and gives it back if it fails.
    $openedBefore = $null
    if (Test-Path -LiteralPath $opened) { $openedBefore = [System.IO.File]::ReadAllBytes($opened) }
    $marker = Join-Path $Install.Folder 'snapshot-interrupted'
    $wasBroken = Test-Path -LiteralPath $marker
    # 1. Load the backup beside the current data. Any failure leaves Bede as it was.
    try {
        Start-Database $Install
        Invoke-BedeCompose $Install @('run', '--rm', '-T', 'migrate') | Out-Null
        Invoke-Sql $Install "CREATE DATABASE $incoming OWNER sage"
        Invoke-Step $Install @('cp', $database, 'db:/var/lib/postgresql/data/bede-snapshot.sql')
        Invoke-Step $Install @('exec', '-T', 'db', 'psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-U', 'sage', '--single-transaction', '-d', $incoming, '-f', '/var/lib/postgresql/data/bede-snapshot.sql')
        # The old settings, where a power cut cannot take them, until Bede has answered.
        Copy-FileAtomically $envFile $envBefore
        # An earlier unfinished restore keeps its own record until one succeeds.
        if (-not $wasBroken) {
            $note = $safety
            if (-not $note) { $note = $LogPath }
            Set-FileAtomically $marker ([System.Text.Encoding]::UTF8.GetPreamble() + [System.Text.Encoding]::UTF8.GetBytes($note + "`r`n"))
        }
    } catch {
        Write-BedeLog ($_ | Out-String)
        Remove-Item -LiteralPath $envBefore -Force -ErrorAction SilentlyContinue
        Invoke-BedeCompose $Install @('exec', '-T', 'db', 'psql', '-X', '-q', '-U', 'sage', '-d', 'postgres', '-c', "DROP DATABASE IF EXISTS $incoming") | Out-Null
        Start-Services $Install | Out-Null
        Set-Status ($T.unchanged + "`r`n" + $LogPath)
        $script:Failed = $true
        return
    } finally {
        Invoke-BedeCompose $Install @('exec', '-T', 'db', 'rm', '-f', '/var/lib/postgresql/data/bede-snapshot.sql') | Out-Null
    }

    # 2. Swap it in. The current database is renamed, not deleted, until Bede answers.
    try {
        Invoke-Step $Install @('down', '--remove-orphans')
        Copy-FileAtomically $newEnv $envFile
        # The restored settings decide the private-network files to use.
        $Install = Get-BedeInstall -Folder $Install.Folder
        Start-Database $Install
        if (Test-Database $Install 'bede') { Invoke-Sql $Install "ALTER DATABASE bede RENAME TO $previous" }
        Invoke-Sql $Install "ALTER DATABASE $incoming RENAME TO bede"
        Set-DatabasePassword $Install $Work
        Invoke-Step $Install @('run', '--rm', '-T', 'migrate')
        if ($ownKit) { Invoke-KitState $Install 'import' $ownKit | Out-Null }
        # An older backup carries no sign-in set-up: keep this computer's, so its password stays closed.
        if ($setUp) { Invoke-KitState $Install 'mark_set_up' | Out-Null }
        # A backup brings back who was signed in, and any pause on sign-in, of the day it was made.
        Invoke-Step $Install @('run', '--rm', '--no-deps', '-T', '--entrypoint', 'python', 'api', '-m', 'scripts.signin_gate', 'after-restore')
        Set-FileAtomically $opened ([System.Text.Encoding]::UTF8.GetBytes($id + "`r`n" + $safety + "`r`n"))
        Start-Restored $Install (Join-Path $new 'caddy')
    } catch {
        Write-BedeLog ($_ | Out-String)
        $script:Failed = $true
        try {
            Invoke-BedeCompose $Install @('down', '--remove-orphans') | Out-Null
            if ($openedBefore) { Set-FileAtomically $opened $openedBefore }
            elseif (Test-Path -LiteralPath $opened) { Remove-Item -LiteralPath $opened -Force }
            Copy-FileAtomically $envBefore $envFile
            $Install = Get-BedeInstall -Folder $Install.Folder
            Start-Database $Install
            if (Test-Database $Install $previous) {
                if (Test-Database $Install 'bede') { Invoke-Sql $Install "ALTER DATABASE bede RENAME TO $incoming" }
                Invoke-Sql $Install "ALTER DATABASE $previous RENAME TO bede"
            }
            Invoke-Sql $Install "DROP DATABASE IF EXISTS $incoming"
            Set-DatabasePassword $Install $Work
            Start-Restored $Install (Join-Path $before 'caddy')
            if (-not $wasBroken) { Remove-Item -LiteralPath $marker -ErrorAction SilentlyContinue }
            Remove-Item -LiteralPath $envBefore -Force -ErrorAction SilentlyContinue
            Set-Status ($T.rolledBack + "`r`n" + $LogPath)
        } catch {
            Write-BedeLog ($_ | Out-String)
            $kept = $safety
            if (-not $kept) { $kept = $LogPath }
            Set-Status ($T.brokenRestore + "`r`n" + $kept)
        }
        return
    }
    $earlier = ''
    if ($wasBroken) { $earlier = "$(Get-Content -LiteralPath $marker -TotalCount 1 -Encoding UTF8)".Trim() }
    if ($safety) { Invoke-BedeCompose $Install @('exec', '-T', 'db', 'psql', '-X', '-q', '-U', 'sage', '-d', 'postgres', '-c', "DROP DATABASE IF EXISTS $previous") | Out-Null }
    Remove-Item -LiteralPath $marker, $opened -ErrorAction SilentlyContinue
    if ($safety) { Remove-Item -LiteralPath $envBefore -Force -ErrorAction SilentlyContinue }
    Remove-OlderSettings $Install
    $keyLine = ''
    $kit = $null
    try { $kit = Get-KitPublic (Invoke-KitState $Install 'public') } catch { Write-BedeLog ($_ | Out-String) }
    if ($kit) {
        # The computer's Kit, or on a computer without one, the backup's.
        Set-Content -LiteralPath $keyFile -Value $kit.Public -Encoding Ascii
        Set-SnapshotState $Install 'kit_id' $kit.Id
        if ($ownKey -and -not $hadKit -and $ownKey -cne $kit.Public) { $keyLine = $T.kitMoved + ' ' + $kit.Id }
        elseif ($kit.Public -ceq $public) { $keyLine = $T.kitSame }
        elseif ($ownKit) { $keyLine = $T.kitOwn + ' ' + $kit.Id }
        else { $keyLine = $T.kitFrom + ' ' + $kit.Id }
        if ($kit.Public -cne $ownKey -and $kit.Public -cne $public) { Set-SnapshotState $Install 'code_confirmed' '' }
    } else { $keyLine = $T.kitNeeded }
    # Only what was just typed has been proven to be on paper.
    if ((Test-Path -LiteralPath $keyFile) -and (Get-Content -LiteralPath $keyFile -Raw).Trim() -ceq $public) { Set-CodeConfirmed $Install }
    Set-SnapshotState $Install 'restored' (Get-Now)
    $message = $T.restored
    try {
        Save-Gathered $Install (Join-Path $Work 'after')
        $after = Get-Summary $Install $Work 'after'
        $message += "`r`n" + $T.counted + ': ' + (Format-Counts $after)
        if ($after.children -ne $inFile.children -or $after.records -ne $inFile.records) { $message += "`r`n" + $T.differ }
    } catch { Write-BedeLog ($_ | Out-String) }
    if ($keyLine) { $message += "`r`n" + $keyLine }
    if ($safety) { $message += "`r`n" + $T.keptAt + ":`r`n" + $safety }
    if ($earlier -and $earlier -cne $safety -and (Test-Path -LiteralPath $earlier)) { $message += "`r`n" + $T.earlier + "`r`n" + $earlier }
    [System.Windows.Forms.MessageBox]::Show($message, $T.title) | Out-Null
    Set-Status $message
}

function Invoke-SourceSetup {
    # Source checkout: prepare the computer, ask the questions in the browser,
    # start Bede, then open the first sign-in page.
    $prepare = Join-Path $PSScriptRoot 'Setup-Bede.ps1'
    if (-not $BedeFolder -and (Test-Path -LiteralPath $prepare)) {
        # Before its files are updated, so the older Bede still works as it did.
        if (Test-OlderBede (Join-Path $env:LOCALAPPDATA 'Bede\app')) { $script:Failed = $true; Set-Status $T.engine_older_bede; return }
        Set-Status $T.preparing
        $prepared = Invoke-ChildScript $prepare @()
        if ($prepared.Code -eq 3010) { Set-Status $T.restart; return }
        if ($prepared.Code -ne 0) { throw 'Preparing this computer failed.' }
        # Anything installed a moment ago is not yet on this process's PATH.
        $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
    }
    $install = Find-BedeInstall -Folder $BedeFolder -ScriptRoot $PSScriptRoot -LocalAppData $env:LOCALAPPDATA
    if (-not $install -or $install.Kind -ne 'source') { Set-Status $T.notInstalled; return }
    Reset-HomeDevicesQuestion
    if (-not (Start-Engine $install)) { return }
    if (Test-RestoreNeeded $install) { return }
    Set-Status $T.preparing
    $build = Invoke-BedeDocker -Folder $install.Folder -Arguments @(
        'build', '-q', '-t', 'bede-setup-wizard', '-f', 'scripts/setup_wizard/Dockerfile', '.')
    if ($build.Code -ne 0) { throw 'The setup pages could not be prepared.' }

    $address = ''
    $network = Get-NetIPConfiguration -ErrorAction SilentlyContinue |
        Where-Object { $_.IPv4DefaultGateway } | Select-Object -First 1
    if ($network) { $address = @($network.IPv4Address)[0].IPAddress }

    Set-Status $T.browser
    Invoke-BedeDocker -Arguments @('rm', '-f', $WizardName) | Out-Null
    $script:wizardOpened = $false
    try {
        $wizard = Invoke-BedeDocker -Folder $install.Folder -WhileRunning { Watch-Wizard } -Arguments @(
            'run', '--rm', '--name', $WizardName, '-p', '127.0.0.1:8765:8765',
            '-e', ('HOST_LAN_IP=' + $address), '-v', ($install.Folder + ':/repo'), 'bede-setup-wizard')
    } finally {
        Remove-Item -LiteralPath (Join-Path $install.Folder 'local-ai.json') -ErrorAction SilentlyContinue
    }
    # A declined notice must never fall through to an earlier configuration.
    if ($wizard.Code -ne 0) { Set-Status $T.declined; return }
    if (-not (Test-Path -LiteralPath (Join-Path $install.Folder '.env'))) { Set-Status $T.declined; return }

    Set-Status $T.starting
    # Sign-in secrets are kept as one-way hashes, using the API image.
    Invoke-BedeCompose $install @('run', '--rm', '--no-deps', '--build', '-T', '-v', ($install.Folder + ':/host'),
        'api', 'python', 'core/env_secret.py', '/host/.env') | Out-Null
    if ((Invoke-BedeCompose $install @('up', '-d', '--build')).Code -ne 0 -or -not (Wait-BedeHealthy)) {
        Set-Status $T.notStarted
        return
    }
    Set-Status $T.ready
    Open-SignInHelp -Install $install -FirstTime
}

function Invoke-ReleaseInstall {
    $context = @('-Context', 'homeschool')
    $campus = ''
    if (-not (Ask-YesNo $T.installWhere)) {
        Add-Type -AssemblyName Microsoft.VisualBasic
        $campus = [Microsoft.VisualBasic.Interaction]::InputBox($T.campusAsk, $T.title)
        if ($campus -cnotmatch '^[a-z0-9][a-z0-9_-]{2,63}$') { Set-Status $T.badCampus; return }
        $context = @('-Context', 'campus', '-CampusId', $campus)
    }
    $runtime = 'Bede\Homeschool\local\bede-operator'
    $project = 'bede_homeschool_local'
    if ($campus) { $runtime = 'Bede\Campus\' + $campus + '\bede-operator'; $project = 'bede_campus_' + $campus.Replace('-', '_') }
    Reset-HomeDevicesQuestion
    if (-not (Start-Engine @{ Kind = 'release'; Folder = (Join-Path $env:LOCALAPPDATA $runtime); Project = $project })) { return }
    Set-Status $T.preparing
    # A setup page left from an earlier try must not be opened or reused.
    Invoke-BedeDocker -Arguments @('rm', '-f', $WizardName) | Out-Null
    $script:wizardOpened = $false
    $result = Invoke-ChildScript (Join-Path $PSScriptRoot 'Install-Bede.ps1') $context { Watch-Wizard }
    $message = Get-InstallMessage -Output $result.Output -Text $T
    if (-not $message) { throw 'The installation did not finish.' }
    if ($result.Code -ne 0 -and $message -cne $T.declined) {
        $script:Failed = $true
        $message += "`r`n`r`n" + $T.details + "`r`n" + $LogPath
    }
    Set-Status $message
    # The label is short; a dialog shows all of it.
    $closing = $script:CloseWhenDone -and $message -ceq $T.declined
    if ($message -cne $T.ready -and -not $closing) { Show-BedeMessage $message }
}

function Invoke-BedeAction([string]$Name) {
    $script:Busy = $true
    $primaryButton.Enabled = $false
    $helpButton.Enabled = $false
    $backupButton.Enabled = $false
    $restoreButton.Enabled = $false
    $progress.Visible = $true
    try {
        $install = Find-BedeInstall -Folder $BedeFolder -ScriptRoot $PSScriptRoot -LocalAppData $env:LOCALAPPDATA
        switch ($Name) {
            'Setup'   { Invoke-SourceSetup }
            'Install' { Invoke-ReleaseInstall }
            'Open' {
                if (-not $install) { Set-Status $T.notInstalled }
                elseif (Start-Bede $install) { Start-Process 'https://localhost' }
            }
            'Backup' { if (-not $install) { Set-Status $T.notInstalled } else { Invoke-Snapshot -Install $install } }
            'Restore' { if (-not $install) { Set-Status $T.notInstalled } else { Invoke-Snapshot -Install $install -Restore } }
            'SignInHelp' {
                if (-not $install) { Set-Status $T.notInstalled }
                else { Open-SignInHelp -Install $install -FirstTime:$FirstTime }
            }
        }
    } catch {
        $script:Failed = $true
        Write-BedeLog ($_ | Out-String)
        Set-Status ($T.failed + "`r`n" + $LogPath)
    } finally {
        $script:Busy = $false
        $primaryButton.Enabled = $true
        $helpButton.Enabled = $true
        $backupButton.Enabled = $true
        $restoreButton.Enabled = $true
        $progress.Visible = $false
        Update-Buttons
    }
    if ($script:CloseWhenDone) { $form.Close() }
}

function Update-Buttons {
    $install = Find-BedeInstall -Folder $BedeFolder -ScriptRoot $PSScriptRoot -LocalAppData $env:LOCALAPPDATA
    $backupLabel.Text = Get-BackupStatus $install
    $setUp = $install -and (Test-Path -LiteralPath (Join-Path $install.Folder '.env'))
    if ($setUp) {
        $script:primary = 'Open'
        $primaryButton.Text = $T.openBede
    } else {
        $script:primary = 'Setup'
        if (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'Install-Bede.ps1')) { $script:primary = 'Install' }
        $primaryButton.Text = $T.setUp
    }
}

$primaryButton.Add_Click({ Invoke-BedeAction $script:primary })
$helpButton.Add_Click({ Invoke-BedeAction 'SignInHelp' })
$backupButton.Add_Click({ Invoke-BedeAction 'Backup' })
$restoreButton.Add_Click({ Invoke-BedeAction 'Restore' })
$closeButton.Add_Click({ $form.Close() })
$form.Add_FormClosing({
    if ($script:Busy) {
        $_.Cancel = $true
        if (Stop-Wizard) { $script:CloseWhenDone = $true }
        elseif (-not $script:CloseWhenDone) { Show-BedeMessage $T.busy }
    }
})

if ($SelfTest) {
    foreach ($key in $BedeText.en.Keys) {
        if (-not $BedeText.es[$key]) { throw ('Missing Spanish wording: ' + $key) }
    }
    $form.Dispose()
    Write-Output 'BedeControl self-test passed'
    exit 0
}

Update-Buttons
if ($Action -ne 'Menu') {
    $form.Add_Shown({ Invoke-BedeAction $Action })
}
[void]$form.ShowDialog()
if ($script:Failed) { exit 1 }
