fn main() {
    let config = slint_build::CompilerConfiguration::new()
        .with_style("fluent-light".into())
        .with_bundled_translations("traducciones")
        .with_default_translation_context(slint_build::DefaultTranslationContext::None);
    // Las pruebas buscan los botones por su nombre; en release solo si se pide (CI).
    let config = if std::env::var("PROFILE").is_ok_and(|p| p == "debug") {
        config.with_debug_info(true)
    } else {
        config
    };
    slint_build::compile_with_config("ui/principal.slint", config).expect("la interfaz no compila");
}
