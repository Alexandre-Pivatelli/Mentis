from decimal import Decimal
import re

from django import forms
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm, UserCreationForm
from django.db import transaction

from .models import Aluno, AvaliacaoSite, Curriculo, Disciplina, Material, Professor, Usuario


class EditarMaterialForm(forms.ModelForm):
    url = forms.URLField(
        label='Link do material', max_length=200,
        widget=forms.URLInput(attrs={'placeholder': 'https://'}),
    )

    class Meta:
        model = Material
        fields = ('disciplina', 'titulo', 'tipo', 'url', 'descricao')
        labels = {'titulo': 'Título', 'descricao': 'Descrição (opcional)'}
        widgets = {'descricao': forms.Textarea(attrs={'rows': 4})}

    def clean_url(self):
        url = self.cleaned_data['url']
        if not url.lower().startswith(('https://', 'http://')):
            raise forms.ValidationError('Informe um link HTTP ou HTTPS.')
        return url


class FotoPerfilInput(forms.ClearableFileInput):
    template_name = 'includes/foto_input.html'


class FotoPerfilField(forms.ImageField):
    def __init__(self, **kwargs):
        super().__init__(
            label='Foto de perfil (opcional)', required=False,
            help_text='PNG, JPEG ou WebP, até 5 MB.',
            widget=FotoPerfilInput(attrs={'accept': 'image/png,image/jpeg,image/webp'}),
            **kwargs,
        )

    def to_python(self, data):
        if data and data.size > 5 * 1024 * 1024:
            raise forms.ValidationError('Escolha uma imagem de até 5 MB.')
        foto = super().to_python(data)
        if foto and foto.image.format not in {'JPEG', 'PNG', 'WEBP'}:
            raise forms.ValidationError('Use uma imagem PNG, JPEG ou WebP.')
        return foto


class CadastroForm(UserCreationForm):
    foto = FotoPerfilField()
    user_type = forms.ChoiceField(label='Quero participar como', choices=[
        ('estudante', 'Estudante'), ('professor', 'Professor')], widget=forms.RadioSelect)
    nome = forms.CharField(label='Nome completo', max_length=150,
                           widget=forms.TextInput(attrs={'autocomplete': 'name'}))
    email = forms.EmailField(label='E-mail', max_length=254,
                             widget=forms.EmailInput(attrs={'autocomplete': 'email'}))
    # Gerado automaticamente a partir do e-mail; o aluno não precisa digitá-lo.
    username = forms.CharField(required=False, max_length=150, widget=forms.HiddenInput())
    nivel_estudo = forms.ChoiceField(label='Nível de estudo', required=False,
        choices=[('', 'Selecione seu nível de estudo'), *Aluno.NivelEstudo.choices])
    serie = forms.ChoiceField(label='Série ou período', required=False, choices=[
        ('', 'Selecione sua série ou período'),
        ('Ensino fundamental', [(f'F{i}', f'{i}º ano') for i in range(1, 10)]),
        ('Ensino médio', [(f'M{i}', f'{i}º ano') for i in range(1, 4)]),
        ('Graduação', [(f'G{i}', f'{i}º período') for i in range(1, 21)]),
    ])
    escola = forms.CharField(label='Escola ou instituição (opcional)', max_length=150, required=False)
    formacao = forms.CharField(label='Formação', max_length=200, required=False)
    valor_hora = forms.DecimalField(label='Valor da aula por hora (R$)', max_digits=8,
        decimal_places=2, min_value=Decimal('0.01'), required=False,
        widget=forms.NumberInput(attrs={'step': '0.01', 'min': '0.01', 'inputmode': 'decimal'}))
    modalidade = forms.ChoiceField(label='Modalidade', required=False, choices=[
        ('', 'Selecione'), ('ONLINE', 'Online'), ('PRESENCIAL', 'Presencial'), ('HIBRIDA', 'Online e presencial')])
    curriculos = forms.ModelMultipleChoiceField(
        queryset=Curriculo.objects.order_by('sigla'),
        required=False,
        label='Currículos que você ensina',
        help_text='Escolha um ou mais: ENEM, Vestibular, IB, AP etc.',
        widget=forms.CheckboxSelectMultiple,
    )
    disciplina_principal = forms.CharField(
        label='Disciplina principal', max_length=100, required=False, widget=forms.Select(),
    )
    bio = forms.CharField(
        label='Seu resumo (opcional)', max_length=300, required=False,
        widget=forms.Textarea(attrs={'rows': 4, 'maxlength': '300'}),
    )

    class Meta(UserCreationForm.Meta):
        model = Usuario
        fields = ('user_type', 'nome', 'foto', 'username', 'email', 'password1', 'password2',
                  'nivel_estudo', 'serie', 'escola', 'formacao', 'disciplina_principal',
                  'valor_hora', 'modalidade', 'curriculos', 'bio')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['password1'].label = 'Senha'
        self.fields['password1'].help_text = 'Use pelo menos 8 caracteres. Evite senhas comuns.'
        self.fields['password2'].label = 'Confirmar senha'
        self.fields['password2'].help_text = ''
        for name in ('password1', 'password2'):
            self.fields[name].widget.attrs['autocomplete'] = 'new-password'

        nomes_banco = list(Disciplina.objects.order_by('nome').values_list('nome', flat=True))
        nomes_padrao = ['Matemática', 'Português', 'Redação', 'Química', 'Física', 'História',
                        'Geografia', 'Biologia', 'Inglês']
        opcoes_disc = nomes_banco if nomes_banco else nomes_padrao
        self.fields['disciplina_principal'].widget.choices = [
            ('', 'Selecione a disciplina'),
            *[(nome, nome) for nome in opcoes_disc],
        ]

        placeholders = {
            'nome': 'Como você se chama?',
            'email': 'voce@exemplo.com',
            'password1': 'Crie uma senha',
            'password2': 'Confirme sua senha',
            'escola': 'Nome da sua escola',
            'formacao': 'Ex.: Licenciatura em Matemática',
            'valor_hora': 'R$ 60,00',
            'bio': (
                'Estou no 2º ano do ensino médio e quero melhorar em Matemática. '
                'Aprendo melhor com exemplos práticos e exercícios passo a passo.'
            ),
        }
        for name, texto in placeholders.items():
            self.fields[name].widget.attrs['placeholder'] = texto

        self.fields['nome'].help_text = 'Use o nome pelo qual quer ser reconhecido.'
        self.fields['email'].help_text = 'Seu e-mail será usado para acessar a conta.'
        self.fields['escola'].help_text = 'Você pode adicionar ou alterar depois.'
        self.fields['valor_hora'].help_text = 'Informe o valor de uma aula de 60 minutos.'
        self.fields['bio'].help_text = 'O que você quer aprender? Como gosta de estudar?'
        self.fields['nivel_estudo'].label = 'Nível de estudo'
        self.fields['serie'].label = 'Série ou etapa'

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if Usuario.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('Este e-mail já está cadastrado. Entre com sua conta.')
        return email

    def _gerar_username(self, email):
        '''Cria um nome de usuário único a partir do e-mail, sem caracteres inválidos.'''
        base = re.sub(r'[^\w.+-]', '', (email or '').split('@')[0])[:140] or 'usuario'
        candidato, n = base, 1
        while Usuario.objects.filter(username=candidato).exists():
            n += 1
            candidato = f'{base}{n}'
        return candidato

    def clean(self):
        data = super().clean()
        tipo = data.get('user_type')

        if not data.get('username'):
            data['username'] = self._gerar_username(data.get('email'))

        if tipo == 'professor':
            for field in ('formacao', 'valor_hora', 'modalidade'):
                if not data.get(field) and field not in self.errors:
                    self.add_error(field, 'Preencha este campo para criar seu perfil de professor.')
            if not data.get('curriculos') and 'curriculos' not in self.errors:
                self.add_error('curriculos', 'Escolha pelo menos um currículo que você ensina.')

        if tipo == 'estudante':
            for field in ('nivel_estudo', 'serie'):
                if not data.get(field) and field not in self.errors:
                    self.add_error(field, 'Selecione este campo para criar seu perfil de estudante.')
            nivel, serie = data.get('nivel_estudo'), data.get('serie')
            prefix = {'FUNDAMENTAL': 'F', 'MEDIO': 'M', 'GRADUACAO': 'G'}.get(nivel)
            if prefix and serie:
                if not serie.startswith(prefix):
                    self.add_error('serie', 'Escolha uma série ou período correspondente ao nível de estudo.')
                else:
                    data['serie'] = f"{int(serie[1:])}º {'período' if prefix == 'G' else 'ano'}"
        return data

    @transaction.atomic
    def save(self):
        user = super().save(commit=False)
        resumo = (self.cleaned_data.get('bio') or '').strip()
        user.bio = resumo
        user.save()

        if self.cleaned_data['user_type'] == 'professor':
            professor = Professor.objects.create(
                usuario=user,
                bio=resumo,
                formacao=self.cleaned_data['formacao'],
                valor_hora=self.cleaned_data['valor_hora'],
                modalidade=self.cleaned_data['modalidade'],
            )
            nome_disc = (self.cleaned_data.get('disciplina_principal') or '').strip()
            if nome_disc:
                disciplina, _ = Disciplina.objects.get_or_create(nome=nome_disc)
                professor.disciplinas.add(disciplina)
            professor.curriculos.set(self.cleaned_data.get('curriculos') or [])
        else:
            Aluno.objects.create(
                usuario=user,
                nivel_estudo=self.cleaned_data['nivel_estudo'],
                serie=self.cleaned_data['serie'],
                novato=True,
                escola=self.cleaned_data.get('escola', ''),
            )
        return user


class LoginForm(AuthenticationForm):
    error_messages = {
        'invalid_login': 'Usuário ou senha incorretos. Confira os dados e tente novamente.',
        'inactive': 'Usuário ou senha incorretos. Confira os dados e tente novamente.',
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['username'].label = 'Nome de usuário'
        self.fields['username'].widget.attrs.update({'autocomplete': 'username', 'autocapitalize': 'none'})
        self.fields['password'].label = 'Senha'
        self.fields['password'].widget.attrs['autocomplete'] = 'current-password'


class EditarPerfilForm(forms.ModelForm):
    foto = FotoPerfilField()

    class Meta:
        model = Usuario
        fields = ('nome', 'username', 'email', 'bio', 'foto')
        labels = {'nome': 'Nome completo', 'username': 'Nome de usuário', 'email': 'E-mail'}
        widgets = {'bio': forms.Textarea(attrs={'rows': 4})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.professor = Professor.objects.filter(usuario=self.instance).first() if self.instance.pk else None
        if self.professor:
            self.initial['bio'] = self.professor.bio

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if Usuario.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('Este e-mail já está cadastrado em outra conta.')
        return email

    @transaction.atomic
    def save(self):
        user = super().save()
        if self.professor:
            self.professor.bio = self.cleaned_data['bio']
            self.professor.save(update_fields=['bio'])
        return user


class RedefinirSenhaForm(PasswordChangeForm):
    error_messages = {
        **PasswordChangeForm.error_messages,
        'password_incorrect': 'Sua senha atual está incorreta. Confira e tente novamente.',
        'password_mismatch': 'As duas senhas não coincidem.',
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['old_password'].label = 'Senha atual'
        self.fields['old_password'].widget.attrs.update({
            'placeholder': 'Digite sua senha atual',
            'autocomplete': 'current-password',
        })
        self.fields['old_password'].widget.attrs.pop('autofocus', None)
        self.fields['new_password1'].label = 'Nova senha'
        self.fields['new_password1'].widget.attrs.update({
            'placeholder': 'Digite sua nova senha',
            'autocomplete': 'new-password',
        })
        self.fields['new_password2'].label = 'Confirmar nova senha'
        self.fields['new_password2'].widget.attrs.update({
            'placeholder': 'Repita sua nova senha',
            'autocomplete': 'new-password',
        })


class AvaliacaoSiteForm(forms.ModelForm):
    nota = forms.TypedChoiceField(label='Sua nota para a Mentis', coerce=int,
        choices=[(i, str(i)) for i in range(1, 6)], widget=forms.RadioSelect,
        help_text='1 = muito ruim · 5 = excelente')
    comentario = forms.CharField(label='Como foi sua experiência?', max_length=1500,
        widget=forms.Textarea(attrs={'rows': 4, 'placeholder': 'Conte o que funcionou bem e o que podemos melhorar…'}),
        help_text='Até 1.500 caracteres. Seu nome e a data ficarão visíveis na página principal.')

    class Meta:
        model = AvaliacaoSite
        fields = ('nota', 'comentario')


class CurriculosProfessorForm(forms.ModelForm):
    curriculos = forms.ModelMultipleChoiceField(
        queryset=Curriculo.objects.order_by('sigla'),
        required=False,
        label='Currículos em que você leciona',
        help_text='Escolha um ou mais: ENEM, Vestibular, IB, AP etc.',
        widget=forms.CheckboxSelectMultiple,
    )

    class Meta:
        model = Professor
        fields = ('curriculos',)