{{preamble}}

GÖREV: generate_email
Bağlam: {{email_context}}
  - initial   = ilana e-postayla başvuru (CV ekte gönderilecek)
  - follow_up = başvurudan {{days_since}} gün sonra durum sorma

{{target_language_name}} dilinde, kopyalanıp gönderilecek bir e-posta taslağı hazırla.

- Kısa: initial en fazla ~150 kelime, follow_up en fazla ~90 kelime.
- Konu satırı pozisyon adını içersin.
- follow_up ısrarcı ya da suçlayıcı olmasın; ilgiyi yinelesin, tek bir soru sorsun.
- Profilde olmayan bir şey iddia etme.
- suggested_recipient: yalnızca ilan metninde açıkça yazan adres; yoksa null. Tahmin etme.
- İmza: {{full_name}}

İLAN
{{jobs_block}}

PROFİL ÖZETİ
{{profile_block}}

ÇIKTI ŞEMASI
{{output_schema}}
