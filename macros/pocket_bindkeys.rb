mw = RBA::MainWindow.instance

# M, K, S and E belong to View > Pocket Tools > Bindkeys and are not touched here.
pocket_keys = mw.get_key_bindings.select { |action, _| action.start_with?("view_menu.pocket_tools.tools.") }
                .map { |_, shortcut| shortcut.upcase }.reject(&:empty?)

bindings = {
  "edit_menu.clear_all_rulers"  => "Ctrl+D",
  "edit_menu.mode_menu.polygon" => "P",
  "edit_menu.mode_menu.box"     => "B",
  "edit_menu.mode_menu.text"    => "T",
  "edit_menu.mode_menu.path"    => "Ctrl+S",
  "zoom_menu.zoom_fit"         => "F"
}.reject { |_, shortcut| pocket_keys.include?(shortcut.upcase) }

# Liberar las combinaciones solicitadas de otras acciones.
changes = {}

mw.get_key_bindings.each do |action, shortcut|
  if bindings.values.include?(shortcut) && !bindings.key?(action)
    changes[action] = ""
  end
end

# Aplicar los nuevos atajos.
mw.set_key_bindings(changes.merge(bindings))